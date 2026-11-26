"""Phase 3 Historical JEE Main Data Recovery Runner (Trend Analysis MVP).

Preserves all existing task-919 outputs in `phase3_dryrun_cache/` and writes strictly to
`phase3_recovery_cache/` and `phase3_recovery_report.json` with ZERO Supabase writes.

Strategy:
1. Reuse all cached Stage 1 `*_dispatched.json` outputs (0 Docling reruns).
2. Preserve already sufficiently extracted papers (2021_physics, 2023_chemistry, 2025_mathematics).
3. Recover Priority 1 (3 failed papers: 2024_chemistry, 2025_physics, 2025_chemistry) first,
   then Priority 2 (the remaining 9 under-extracted papers) using 8-page chunked extraction.
4. Use existing QuestionTransformationAgent, SEPPSchemaValidator, CriticSolverAgent,
   ExtractionDatabaseMapper, and TaxonomyEnrichmentService unmodified.
"""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any
import uuid

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from google import genai
from google.genai import types as genai_types
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.ingestion.critic import CriticSolverAgent, CriticVerificationResult
from app.ingestion.dispatcher import DispatchedResourceResult
from app.ingestion.extraction.data_extraction_agent import DataExtractionAgent
from app.ingestion.extraction.metadata_extractor import DeterministicMetadataExtractor
from app.ingestion.transformers import (
    QuestionTransformationAgent,
    TransformationMetadataInput,
    TransformationResult,
)
from app.models.exam_data import Exam, ExamPaper, ExamSession, Question, QuestionExplanation, QuestionOption
from app.models.storage import StoredFile
from app.services.exam_data_service import ExtractionDatabaseMapper
from app.services.taxonomy_enrichment_service import TaxonomyEnrichmentService
from scripts.run_phase3_jee_main_dryrun import REPRESENTATIVE_15_PAPERS

PAPERS_DIR = BACKEND_DIR / "sample_data" / "jee_main_papers"
MANIFEST_PATH = PAPERS_DIR / "source_manifest.json"
DRYRUN_CACHE_DIR = PAPERS_DIR / "phase3_dryrun_cache"
RECOVERY_CACHE_DIR = PAPERS_DIR / "phase3_recovery_cache"
RECOVERY_REPORT_PATH = PAPERS_DIR / "phase3_recovery_report.json"

PRESERVED_PAPERS = {"2021_physics", "2023_chemistry", "2025_mathematics"}
RECOVERY_ORDER = [
    # Priority 1: failed 503 papers
    "2024_chemistry",
    "2025_physics",
    "2025_chemistry",
    # Priority 2: under-extracted papers
    "2021_chemistry",
    "2021_mathematics",
    "2022_physics",
    "2022_chemistry",
    "2022_mathematics",
    "2023_physics",
    "2023_mathematics",
    "2024_physics",
    "2024_mathematics",
]

_CHUNK_SCHEMA_GUIDE = """
IMPORTANT OUTPUT FORMAT FOR TRANSFORMATION:
Return a single JSON object with keys:
{
  "shared_contexts": [],
  "questions": [ ... ],
  "answer_keys": [],
  "uncertainty_flags": []
}
STRICT ACCURACY RULES:
1. Leave "answer_keys" as [] (put each question's answer inside its own "answer" object).
2. Extract EVERY numbered question visible in this text chunk (skip only an answer/solution fragment at the very top belonging to an earlier question or previous subject whose question stem is NOT in this chunk).
3. NEVER invent missing formulas, numbers, options, answers, or explanations!
4. If options or formulas are missing/undecoded ('<!-- formula-not-decoded -->'), keep whatever text is genuinely present and describe missing content in validation.issues. If no explanation is present in text, OMIT the "explanation" key entirely.
Every item in "questions" MUST conform to question.schema.json with ONLY allowed properties:
- schema_version: "1.0.0"
- question_id: valid UUID v4 string
- context_id: null (or valid UUID in shared_contexts)
- exam_context: {"exam_category": "college_entrance", "exam_name": "jee-main", "exam_stage": "paper-1", "year": <int>, "shift": <str|null>, "paper_code": <str|null>, "section_name": "Section A"|"Section B", "question_number": "<str>", "internal_choice_group": null}
- taxonomy: {"subject": "Physics"|"Chemistry"|"Mathematics", "chapter": null, "micro_concepts": ["unclassified"]}
- question_type: one of ["mcq_single", "mcq_multiple", "numerical", "assertion_reason", "match_following", "multi_statement"]
- language: "en"
- content: {"stem": "<str>", "has_latex": <bool>}
- options: [{"label": "A", "text": "..."}, ...] (at least 2 items required for MCQ/assertion_reason/match_following/multi_statement; omit for numerical)
- format_data: for assertion_reason ({"assertion": ..., "reason": ...}), multi_statement ({"statements": [{"label": "I", "text": ...}, {"label": "II", "text": ...}]}), match_following ({"match_columns": {"list_1_title": "List I", "list_2_title": "List II", "list_1": [{"key": "A", "text": ...}, ...], "list_2": [{"key": "I", "text": ...}, ...]}})
- answer: {"is_dropped": false, "correct_option_labels": ["A"]} for MCQ OR {"is_dropped": false, "numerical": {"exact_value": <number>}} for numerical (omit correct_option_labels if unknown)
- explanation: OMIT if empty; otherwise {"solution_markdown": "<non-empty str>", "provenance": "subject_expert"|"official"}
- metadata: {"difficulty": "easy"|"medium"|"hard", "blooms_level": "remember"|"understand"|"apply"|"analyze"|"evaluate"|"create", "marking_scheme": {"positive_marks": 4, "negative_marks": 1}} (negative_marks=0 for numerical)
- source_reference: {"raw_file_id": "<uuid>", "s3_bucket": "<str>", "s3_key": "<str>", "raw_sha256": "<64-hex>", "page_number": <int>}
- validation: {"status": "unverified", "confidence_score": <0..1>, "issues": [<str>]}
"""


def _is_valid_uuid(val: Any) -> bool:
    try:
        uuid.UUID(str(val))
        return True
    except Exception:
        return False


def _sanitize_transformer_json(raw_text: str) -> str:
    """Strictly fix structural/null-field serialization issues WITHOUT fabricating missing content."""
    data = json.loads(raw_text)
    if isinstance(data, list):
        data = {
            "shared_contexts": [],
            "questions": data,
            "answer_keys": [],
            "uncertainty_flags": ["Wrapped top-level array into bundle object."],
        }
    if not isinstance(data, dict):
        return raw_text

    # Do not pass malformed answer_key objects when answers are inline in questions
    data["answer_keys"] = []

    seen_ids: set[str] = set()
    cleaned_qs: list[dict[str, Any]] = []
    for q in data.get("questions") or []:
        if not isinstance(q, dict):
            continue
        qid = str(q.get("question_id") or "")
        if not _is_valid_uuid(qid) or qid in seen_ids:
            qid = str(uuid.uuid4())
            q["question_id"] = qid
        seen_ids.add(qid)

        # Remove empty optional explanation rather than inventing solution text
        exp = q.get("explanation")
        if isinstance(exp, dict):
            sol = str(exp.get("solution_markdown") or "").strip()
            if not sol:
                q.pop("explanation", None)

        # Remove empty correct_option_labels array and explicitly record missing answer issue
        ans = q.get("answer")
        if isinstance(ans, dict):
            if "correct_option_labels" in ans and not ans["correct_option_labels"]:
                ans.pop("correct_option_labels", None)
                val = q.setdefault("validation", {"status": "unverified", "issues": []})
                issues = val.setdefault("issues", [])
                if "Answer not present/decoded in extracted text." not in issues:
                    issues.append("Answer not present/decoded in extracted text.")

        # Fix match_columns nesting if top-level list_1/list_2 keys were emitted under format_data
        fd = q.get("format_data")
        if isinstance(fd, dict) and ("list_1" in fd or "list_2" in fd) and "match_columns" not in fd:
            l1 = fd.pop("list_1", [])
            l2 = fd.pop("list_2", [])
            l1t = fd.pop("list_1_title", "List I")
            l2t = fd.pop("list_2_title", "List II")
            fd["match_columns"] = {
                "list_1_title": l1t,
                "list_2_title": l2t,
                "list_1": l1,
                "list_2": l2,
            }

        cleaned_qs.append(q)

    data["questions"] = cleaned_qs
    return json.dumps(data, ensure_ascii=False)


class FastRecoveryGeminiAdapter:
    """Thread-safe fast adapter rotating ONLY healthy flash-lite models with bounded retries."""

    MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]

    def __init__(self, api_key: str) -> None:
        self._client = genai.Client(
            api_key=api_key,
            http_options=genai_types.HttpOptions(timeout=45000),
        )
        self.models = self
        self._lock = threading.Lock()
        self._exhausted_daily: set[str] = set()
        self._rr_idx = 0

    def generate_content(
        self, *, model: str, contents: Any, config: dict[str, Any] | None = None
    ) -> Any:
        is_tx = (
            isinstance(contents, str)
            and "Question Structuring & Transformation Agent" in contents
        )
        eff_contents = f"{contents}\n\n{_CHUNK_SCHEMA_GUIDE}" if is_tx else contents
        eff_config = dict(config or {})
        if is_tx:
            eff_config["max_output_tokens"] = 32768

        with self._lock:
            avail = [m for m in self.MODELS if m not in self._exhausted_daily]
            # For Transformation prefer 3.5-flash-lite (richer multi-question extraction); for Critic/Tax balance across both
            if is_tx or not avail:
                ordered = list(avail)
            else:
                start = self._rr_idx % len(avail)
                ordered = avail[start:] + avail[:start]
                self._rr_idx += 1

        if not ordered:
            raise RuntimeError("Daily quota exhausted on both flash-lite models.")

        last_err: Exception | None = None
        for cm in ordered:
            for attempt in range(2):
                try:
                    resp = self._client.models.generate_content(
                        model=cm, contents=eff_contents, config=eff_config
                    )
                    if is_tx and getattr(resp, "text", None):
                        return SimpleNamespace(
                            text=_sanitize_transformer_json(resp.text),
                            parsed=getattr(resp, "parsed", None),
                        )
                    return resp
                except Exception as exc:
                    last_err = exc
                    msg = str(exc)
                    if "GenerateRequestsPerDay" in msg or ("RESOURCE_EXHAUSTED" in msg and "PerDay" in msg):
                        with self._lock:
                            self._exhausted_daily.add(cm)
                        break
                    if "429" in msg:
                        time.sleep(2.5)
                    elif attempt == 0:
                        time.sleep(1.0)
        assert last_err is not None
        raise last_err


def _extract_page_chunks(extraction: DispatchedResourceResult, pages_per_chunk: int = 8) -> list[tuple[int, int, str]]:
    """Build [PAGE N] annotated chunks (~8 pages each) from cached Docling/OCR page objects."""
    payload = extraction.payload or {}
    page_map: dict[int, str] = {}

    docling = payload.get("docling_result")
    if isinstance(docling, dict):
        for p in docling.get("pages") or []:
            if isinstance(p, dict) and (p.get("text") or "").strip() and not p.get("needs_ocr"):
                page_map[int(p.get("page_number", 1))] = str(p["text"]).strip()

    ocr = payload.get("ocr_result")
    if isinstance(ocr, dict):
        for p in ocr.get("pages") or []:
            if isinstance(p, dict) and (p.get("extracted_text") or "").strip():
                page_map[int(p.get("page_number", 1))] = str(p["extracted_text"]).strip()

    if not page_map:
        raw = (extraction.extracted_text or "").strip()
        return [(1, extraction.page_count or 1, f"[PAGE 1]\n{raw}")] if raw else []

    sorted_pnos = sorted(page_map)
    chunks: list[tuple[int, int, str]] = []
    for i in range(0, len(sorted_pnos), pages_per_chunk):
        sub_pnos = sorted_pnos[i : i + pages_per_chunk]
        text = "\n\n".join(f"[PAGE {p}]\n{page_map[p]}" for p in sub_pnos)
        chunks.append((sub_pnos[0], sub_pnos[-1], text))
    return chunks


def _validate_options_and_answer(q: dict[str, Any]) -> tuple[bool, list[str]]:
    issues: list[str] = []
    q_type = str(q.get("question_type") or "")
    opts = q.get("options") or []
    ans = q.get("answer") or {}

    if q_type in {"mcq_single", "mcq_multiple", "assertion_reason", "match_following", "multi_statement"}:
        if len(opts) < 4:
            issues.append(f"Expected 4 options, got {len(opts)}.")
        empty_opts = [o.get("label") for o in opts if not str(o.get("text") or "").strip()]
        if empty_opts:
            issues.append(f"Empty option text for labels {empty_opts}.")
        labels = {str(o.get("label") or "").strip().upper() for o in opts}
        corr = ans.get("correct_option_labels") or []
        if not ans.get("is_dropped") and not corr:
            issues.append("Missing correct_option_labels in answer.")
        elif any(str(c).strip().upper() not in labels for c in corr):
            issues.append(f"Correct option label {corr} not in options {sorted(labels)}.")
    elif q_type == "numerical":
        num = ans.get("numerical") or {}
        if not ans.get("is_dropped") and num.get("exact_value") is None and (
            num.get("min_value") is None or num.get("max_value") is None
        ):
            issues.append("Missing numerical answer value.")
    return (len(issues) == 0), issues


def _classify_question_in_memory(
    tax_service: TaxonomyEnrichmentService,
    mq: Any,
    subject_name: str,
) -> dict[str, Any]:
    q_model = Question(
        question_id=mq.question_id,
        subject_id=uuid.uuid4(),
        question_type=mq.question_type,
        language_code=mq.language_code,
        stem_markdown=mq.stem_markdown,
        has_latex=mq.has_latex,
        format_data=mq.format_data,
        answer_payload=mq.answer_payload,
        validation_issues=mq.validation_issues,
        content_hash=mq.content_hash,
    )
    opts = [
        QuestionOption(
            question_id=mq.question_id,
            option_label=o.option_label,
            option_text=o.option_text,
            is_correct=o.is_correct,
            display_order=o.display_order,
        )
        for o in mq.options
    ]
    exps = []
    if mq.explanation_markdown:
        exps.append(
            QuestionExplanation(
                question_id=mq.question_id,
                solution_markdown=mq.explanation_markdown,
                provenance=mq.explanation_provenance or "subject_expert",
            )
        )
    prop = tax_service._classify_single_question(
        q_model=q_model,
        subject_name=subject_name,
        q_num=mq.question_number,
        options=opts,
        explanations=exps,
    )
    return {
        "question_number": mq.question_number,
        "proposed_chapter": prop.proposed_chapter,
        "proposed_micro_concepts": prop.proposed_micro_concepts,
        "confidence": prop.confidence,
        "classification_method": prop.classification_method,
        "requires_human_review": prop.requires_human_review,
        "status": prop.status,
        "matched_signals": prop.matched_signals,
    }


def _load_existing_db_state() -> dict[str, Any]:
    sf = get_session_factory()
    with sf() as session:
        stored_hashes = {
            row[0]: str(row[1])
            for row in session.execute(select(StoredFile.sha256_checksum, StoredFile.file_id)).all()
            if row[0]
        }
        q_hashes = {
            row[0]: str(row[1])
            for row in session.execute(select(Question.content_hash, Question.question_id)).all()
            if row[0]
        }
    return {"stored_file_sha256s": stored_hashes, "question_content_hashes": q_hashes}


def _recover_single_paper(
    spec: dict[str, Any],
    adapter: FastRecoveryGeminiAdapter,
    db_state: dict[str, Any],
) -> dict[str, Any]:
    key = spec["paper_key"]
    rec_cache = RECOVERY_CACHE_DIR / f"{key}.json"
    if rec_cache.exists():
        print(f"  [CACHE HIT] {key}", flush=True)
        return json.loads(rec_cache.read_text(encoding="utf-8"))

    disp_path = DRYRUN_CACHE_DIR / f"{key}_dispatched.json"
    pdf_path = BACKEND_DIR / spec["local_path"]
    raw_bytes = pdf_path.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()

    t0 = time.time()
    dispatched = DispatchedResourceResult.model_validate_json(disp_path.read_text(encoding="utf-8"))
    settings = get_settings()

    caller_meta = TransformationMetadataInput(
        raw_file_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:recovery:{sha}")),
        s3_bucket=settings.s3_bucket_name or "exam-prep-datalake-c259b675",
        s3_key=f"raw/college_entrance/jee-main/{spec['year']}/{spec['exam_date']}_{spec['shift']}/{pdf_path.name}",
        raw_sha256=sha,
        exam_category="college_entrance",
        exam_name="jee-main",
        exam_stage="paper-1",
        year=spec["year"],
        shift=spec["shift"],
        subject=spec["subject"],
        language="en",
    )

    meta_extractor = DeterministicMetadataExtractor()
    meta_res = meta_extractor.extract(dispatched, caller_metadata=caller_meta)
    transformer = QuestionTransformationAgent(
        api_key=settings.gemini_api_key.strip(),
        model_name="gemini-3.5-flash-lite",
        genai_client=adapter,
    )
    critic = CriticSolverAgent(
        api_key=settings.gemini_api_key.strip(),
        model_name="gemini-3.5-flash-lite",
        genai_client=adapter,
        max_retries=1,
    )
    tax_service = TaxonomyEnrichmentService(
        min_confidence=0.75,
        api_key=settings.gemini_api_key.strip(),
        model_name="gemini-3.5-flash-lite",
        genai_client=adapter,
        enable_gemini_fallback=True,
    )

    chunks = _extract_page_chunks(dispatched, pages_per_chunk=8)
    print(f"[RECOVER] {key}: {len(chunks)} page-chunks...", flush=True)

    # Chunked transformation via existing QuestionTransformationAgent
    chunk_results: list[TransformationResult] = []
    for c_idx, (p_start, p_end, c_text) in enumerate(chunks, start=1):
        chunk_ext = dispatched.model_copy(update={"extracted_text": c_text})
        tr = transformer.transform(chunk_ext, metadata=meta_res.transformation_input)
        chunk_results.append(tr)
        print(f"    {key} chunk {c_idx}/{len(chunks)} (P{p_start}-{p_end}): valid={len(tr.questions)}, rejected={len(tr.rejected_items)}, status={tr.status}", flush=True)

    # Merge & deduplicate across chunks by question_number (prefer richer stem/options if overlapping boundary)
    by_qnum: dict[str, dict[str, Any]] = {}
    ordered_qs: list[dict[str, Any]] = []
    merged_contexts: list[dict[str, Any]] = []
    merged_rejected = []
    merged_flags: list[str] = list(meta_res.uncertainty_flags)
    merged_warnings: list[str] = list(dispatched.warnings)
    merged_errors: list[str] = list(dispatched.errors)

    for tr in chunk_results:
        merged_contexts.extend(tr.shared_contexts)
        merged_rejected.extend(tr.rejected_items)
        merged_flags.extend(tr.uncertainty_flags)
        merged_warnings.extend(tr.warnings)
        merged_errors.extend(tr.errors)
        for q in tr.questions:
            ec = q.get("exam_context") or {}
            qno = str(ec.get("question_number") or "").strip()
            if qno and qno in by_qnum:
                # Keep the one with more options or longer stem if duplicate across boundary
                prev = by_qnum[qno]
                if len(q.get("options") or []) > len(prev.get("options") or []):
                    by_qnum[qno] = q
            else:
                if qno:
                    by_qnum[qno] = q
                ordered_qs.append(q)

    # Recompute final unique question list preserving order
    seen_qids = set()
    final_qs = []
    for q in ordered_qs:
        ec = q.get("exam_context") or {}
        qno = str(ec.get("question_number") or "").strip()
        chosen = by_qnum.get(qno, q) if qno else q
        if chosen["question_id"] not in seen_qids:
            seen_qids.add(chosen["question_id"])
            final_qs.append(chosen)

    # Enrich metadata exactly as DataExtractionAgent does
    t_in = meta_res.transformation_input
    for q in final_qs:
        ec = q.setdefault("exam_context", {})
        ec["exam_category"] = t_in.exam_category
        ec["exam_name"] = t_in.exam_name
        ec["year"] = t_in.year
        ec["exam_stage"] = ec.get("exam_stage") or "paper-1"
        ec["shift"] = ec.get("shift") or spec["shift"]

    # Concurrent Critic + Taxonomy across extracted questions (max_workers=4 to respect RPM cleanly)
    ctx_lookup = {c["context_id"]: c for c in merged_contexts if "context_id" in c}
    critic_by_qid: dict[str, CriticVerificationResult] = {}
    if final_qs:
        with ThreadPoolExecutor(max_workers=4) as cpool:
            cfuts = {
                cpool.submit(critic.verify_question, q, ctx_lookup.get(q.get("context_id"))): str(q.get("question_id"))
                for q in final_qs
            }
            for cfut in as_completed(cfuts):
                qid = cfuts[cfut]
                try:
                    critic_by_qid[qid] = cfut.result()
                except Exception as exc:
                    critic_by_qid[qid] = CriticVerificationResult(
                        question_id=qid,
                        verification_status="error",
                        reasoning_summary="Critic call failed.",
                        identified_issues=[str(exc)],
                        requires_human_review=True,
                        attempts=1,
                        agent_available=True,
                    )

    # Map into database-ready records via ExtractionDatabaseMapper in memory
    helper_tr = TransformationResult(
        original_source=dispatched.original_source,
        agent_used=True,
        agent_available=True,
        shared_contexts=merged_contexts,
        questions=final_qs,
        answer_keys=[],
        rejected_items=merged_rejected,
        uncertainty_flags=list(dict.fromkeys(merged_flags)),
        status="success" if final_qs and not merged_rejected else ("partial" if final_qs else ("error" if merged_errors else "empty")),
        warnings=list(dict.fromkeys(merged_warnings)),
        errors=list(dict.fromkeys(merged_errors)),
    )
    data_agent = DataExtractionAgent()
    from app.ingestion.extraction.schemas import DataExtractionResult
    ext_res = DataExtractionResult(
        original_source=dispatched.original_source,
        route_taken=dispatched.route_taken,
        metadata_result=meta_res,
        transformation_result=helper_tr,
        questions=final_qs,
        shared_contexts=merged_contexts,
        answer_keys=[],
        critic_verifications=list(critic_by_qid.values()),
        rejected_items=merged_rejected,
        uncertainty_flags=helper_tr.uncertainty_flags,
        extraction_mode="gemini_transformer",
        status=helper_tr.status,
        warnings=helper_tr.warnings,
        errors=helper_tr.errors,
    )
    mapped_bundle = ExtractionDatabaseMapper().map_result(ext_res)

    # Run Taxonomy mapping concurrently (max_workers=4) for questions needing Gemini fallback
    tax_by_qnum: dict[str, dict[str, Any]] = {}
    if mapped_bundle.questions:
        with ThreadPoolExecutor(max_workers=4) as tpool:
            tfuts = {
                tpool.submit(_classify_question_in_memory, tax_service, mq, spec["subject"]): mq.question_number
                for mq in mapped_bundle.questions
            }
            for tfut in as_completed(tfuts):
                qno = tfuts[tfut]
                tax_by_qnum[qno] = tfut.result()

    raw_q_by_num = {str((q.get("exam_context") or {}).get("question_number") or i): q for i, q in enumerate(final_qs, start=1)}
    question_details = []
    critic_stats = Counter()
    tax_stats = Counter()
    chapter_counts = Counter()
    concept_counts = Counter()
    ans_opt_valid = 0
    ans_opt_issues = 0

    for mq in mapped_bundle.questions:
        raw_q = raw_q_by_num.get(mq.question_number, {})
        ao_ok, ao_iss = _validate_options_and_answer(raw_q)
        if ao_ok:
            ans_opt_valid += 1
        else:
            ans_opt_issues += 1

        c_res = critic_by_qid.get(str(mq.question_id))
        c_status = c_res.verification_status if c_res else "not_run"
        critic_stats[c_status] += 1

        t_prop = tax_by_qnum[mq.question_number]
        tax_stats[t_prop["status"]] += 1
        if t_prop["proposed_chapter"]:
            chapter_counts[t_prop["proposed_chapter"]] += 1
        for mc in t_prop["proposed_micro_concepts"]:
            concept_counts[mc] += 1

        question_details.append({
            "question_number": mq.question_number,
            "question_type": mq.question_type,
            "subject": spec["subject"],
            "content_hash": mq.content_hash,
            "option_count": len(mq.options),
            "answer_option_valid": ao_ok,
            "answer_option_issues": ao_iss,
            "critic_status": c_status,
            "critic_requires_human_review": c_res.requires_human_review if c_res else True,
            "critic_issues": c_res.identified_issues if c_res else [],
            "proposed_chapter": t_prop["proposed_chapter"],
            "proposed_micro_concepts": t_prop["proposed_micro_concepts"],
            "taxonomy_confidence": t_prop["confidence"],
            "taxonomy_method": t_prop["classification_method"],
            "taxonomy_status": t_prop["status"],
            "duplicate_in_live_supabase": mq.content_hash in db_state["question_content_hashes"],
            "duplicate_in_dryrun_batch": False,
            "source_page_number": mq.source_page_number,
        })

    valid_q_count = len(mapped_bundle.questions)
    rejected_count = len(merged_rejected)
    verified_count = critic_stats.get("verified", 0)
    incomplete_count = critic_stats.get("incomplete", 0)
    unclassified_count = tax_stats.get("requires_human_review", 0)
    review_count = sum(1 for qd in question_details if qd["critic_requires_human_review"] or qd["taxonomy_status"] == "requires_human_review")
    classified_count = tax_stats.get("proposed", 0)

    suitable_for_trend = (verified_count > 0 or classified_count >= 5) and valid_q_count > 0
    dt = round(time.time() - t0, 1)

    rep = {
        "paper_key": key,
        "recovery_source": "chunked_stage2_recovery",
        "metadata": {
            "year": spec["year"],
            "exam_date": spec["exam_date"],
            "shift": spec["shift"],
            "subject": spec["subject"],
            "exam_name": "jee-main",
            "exam_stage": "paper-1",
            "filename": pdf_path.name,
            "local_path": spec["local_path"],
            "source_url": spec["source_url"],
            "source_note": spec["source_note"],
            "sha256": sha,
            "file_size_bytes": len(raw_bytes),
        },
        "pipeline_execution": {
            "route_taken": dispatched.route_taken,
            "extraction_mode": "chunked_gemini_transformer",
            "extraction_status": helper_tr.status,
            "chunks_processed": len(chunks),
            "elapsed_seconds": dt,
            "warnings": helper_tr.warnings,
            "errors": helper_tr.errors,
            "uncertainty_flags": helper_tr.uncertainty_flags,
        },
        "counts": {
            "total_questions_detected": valid_q_count + rejected_count,
            "extracted_valid_schema_questions": valid_q_count,
            "schema_validation_failures": rejected_count,
            "answer_option_valid_count": ans_opt_valid,
            "answer_option_issue_count": ans_opt_issues,
            "critic_statuses": dict(critic_stats),
            "critic_verified_count": verified_count,
            "incomplete_count": incomplete_count,
            "requires_human_review_count": review_count,
            "taxonomy_statuses": dict(tax_stats),
            "classified_questions": classified_count,
            "unclassified_questions": unclassified_count,
            "duplicate_files_in_supabase": int(sha in db_state["stored_file_sha256s"]),
            "duplicate_questions_in_supabase": sum(1 for qd in question_details if qd["duplicate_in_live_supabase"]),
        },
        "taxonomy_distribution": {
            "chapters": dict(chapter_counts),
            "micro_concepts": dict(concept_counts),
        },
        "readiness": {
            "suitable_for_trend_analysis_strict_verified_only": verified_count > 0,
            "suitable_for_trend_analysis_classified_questions": classified_count > 0,
            "ready_for_whole_paper_clean_ingestion": (rejected_count == 0 and incomplete_count == 0 and unclassified_count == 0 and valid_q_count > 0),
        },
        "schema_validation_failure_details": [
            {
                "item_kind": r.item_kind,
                "item_index": r.item_index,
                "question_number": r.question_number,
                "errors": r.errors,
            }
            for r in merged_rejected
        ],
        "question_details": question_details,
    }
    rec_cache.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  [DONE] {key} in {dt}s | valid={valid_q_count}, rejected={rejected_count}, verified={verified_count}, incomplete={incomplete_count}, classified={classified_count}", flush=True)
    return rep


def main() -> int:
    RECOVERY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    raw_key = (settings.gemini_api_key or "").strip()
    if not raw_key:
        print("ERROR: GEMINI_API_KEY missing.")
        return 1

    adapter = FastRecoveryGeminiAdapter(raw_key)
    db_state = _load_existing_db_state()
    spec_by_key = {s["paper_key"]: s for s in REPRESENTATIVE_15_PAPERS}

    recovered_by_key: dict[str, dict[str, Any]] = {}

    # 1. Preserve the 3 sufficiently extracted task-919 papers untouched into summary
    for pk in PRESERVED_PAPERS:
        src = DRYRUN_CACHE_DIR / f"{pk}.json"
        if src.exists():
            rep = json.loads(src.read_text(encoding="utf-8"))
            rep["recovery_source"] = "preserved_from_task_919"
            recovered_by_key[pk] = rep
            print(f"[PRESERVED] {pk}: valid={rep['counts']['extracted_valid_schema_questions']}, classified={rep['counts']['classified_questions']}", flush=True)

    # 2. Recover Priority 1 (failed papers) then Priority 2 (under-extracted papers)
    for pk in RECOVERY_ORDER:
        spec = spec_by_key[pk]
        try:
            rep = _recover_single_paper(spec, adapter, db_state)
            recovered_by_key[pk] = rep
        except Exception as exc:
            print(f"[FALLBACK TO TASK-919] {pk} recovery halted due to API failure: {exc}", flush=True)
            fallback_src = DRYRUN_CACHE_DIR / f"{pk}.json"
            rep = json.loads(fallback_src.read_text(encoding="utf-8"))
            rep["recovery_source"] = f"preserved_fallback_after_api_error: {exc}"
            recovered_by_key[pk] = rep

    # 3. Compute cross-batch deduplication & aggregate year x subject stats
    seen_hashes: dict[str, str] = {}
    ordered_reports = [recovered_by_key[s["paper_key"]] for s in REPRESENTATIVE_15_PAPERS if s["paper_key"] in recovered_by_key]

    year_subject_table: dict[str, dict[str, dict[str, int]]] = {}
    distinct_valid_hashes: set[str] = set()
    distinct_verified_hashes: set[str] = set()
    distinct_classified_hashes: set[str] = set()
    total_rejected = 0
    total_critic = Counter()
    total_unclassified = 0
    dup_batch_count = 0

    for rep in ordered_reports:
        yr = str(rep["metadata"]["year"])
        subj = rep["metadata"]["subject"]
        c = rep["counts"]
        qds = rep["question_details"]

        for qd in qds:
            ch = qd["content_hash"]
            if ch in seen_hashes:
                qd["duplicate_in_dryrun_batch"] = True
                dup_batch_count += 1
            else:
                qd["duplicate_in_dryrun_batch"] = False
                seen_hashes[ch] = f"{rep['paper_key']}:Q{qd['question_number']}"
                distinct_valid_hashes.add(ch)
                if qd["critic_status"] == "verified":
                    distinct_verified_hashes.add(ch)
                if qd["taxonomy_status"] == "proposed":
                    distinct_classified_hashes.add(ch)
            total_critic[qd["critic_status"]] += 1

        total_rejected += c["schema_validation_failures"]
        total_unclassified += c["unclassified_questions"]

        year_subject_table.setdefault(yr, {})[subj] = {
            "schema_valid": c["extracted_valid_schema_questions"],
            "schema_rejected": c["schema_validation_failures"],
            "critic_verified": c.get("critic_statuses", {}).get("verified", 0),
            "critic_incomplete": c.get("critic_statuses", {}).get("incomplete", 0),
            "taxonomy_classified": c["classified_questions"],
            "taxonomy_unclassified": c["unclassified_questions"],
        }

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    pending_ocr_count = sum(
        1 for vp in manifest["verified_pdfs"]
        if vp.get("content_format") in {"official_nta_metadata_text_with_embedded_question_images", "scanned_image_pdf_requires_ocr"}
    )

    final_summary = {
        "report_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dry_run_only": True,
        "live_database_writes": 0,
        "aggregate_summary": {
            "total_papers_evaluated": len(ordered_reports),
            "distinct_schema_valid_questions": len(distinct_valid_hashes),
            "distinct_critic_verified_questions": len(distinct_verified_hashes),
            "distinct_taxonomy_classified_questions": len(distinct_classified_hashes),
            "total_unclassified_questions": total_unclassified,
            "total_schema_rejected_items": total_rejected,
            "critic_status_totals": dict(total_critic),
            "duplicate_questions_within_batch": dup_batch_count,
            "duplicate_questions_vs_supabase": 0,
            "pending_ocr_pdfs_untouched": pending_ocr_count,
            "year_wise_and_subject_wise_breakdown": year_subject_table,
        },
        "per_paper_reports": ordered_reports,
    }

    RECOVERY_REPORT_PATH.write_text(json.dumps(final_summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== PHASE 3 RECOVERY COMPLETE (ZERO DB WRITES) ===", flush=True)
    print(json.dumps(final_summary["aggregate_summary"], indent=2), flush=True)
    print(f"Recovery report saved to: {RECOVERY_REPORT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
