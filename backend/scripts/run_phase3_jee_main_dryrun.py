"""Phase 3 Representative JEE Main Paper 1 Ingestion Dry-Run (2021-2025, Physics/Chemistry/Mathematics).

Strictly dry-run only:
- Runs existing unmodified ingestion components:
  Magika -> Docling -> Gemini Extraction -> Schema Validation -> Critic/Solver -> Taxonomy Mapping.
- Uses verified native-text PDFs / shift-subject slices across all 15 year-subject combinations.
- Marks the 82 embedded-image NTA PDFs and 1 scanned PDF from source_manifest.json as `pending_ocr`
  without running OCR or counting metadata-only pages as extracted questions.
- Performs read-only duplicate detection against live Supabase (StoredFile.sha256_checksum and
  Question.content_hash) plus intra-batch duplicate detection.
- Writes ZERO records to live Supabase.
"""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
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
from app.ingestion.critic import CriticSolverAgent
from app.ingestion.dispatcher import DispatchedResourceResult, ParserDispatcher
from app.ingestion.extraction import DataExtractionAgent
from app.ingestion.transformers import QuestionTransformationAgent, TransformationMetadataInput
from app.models.exam_data import Exam, ExamPaper, ExamSession, Question, QuestionExplanation, QuestionOption
from app.models.storage import StoredFile
from app.services.exam_data_service import ExtractionDatabaseMapper
from app.services.taxonomy_enrichment_service import TaxonomyEnrichmentService

PAPERS_DIR = BACKEND_DIR / "sample_data" / "jee_main_papers"
MANIFEST_PATH = PAPERS_DIR / "source_manifest.json"
CACHE_DIR = PAPERS_DIR / "phase3_dryrun_cache"
REPORT_PATH = PAPERS_DIR / "phase3_dryrun_report.json"

# 15 representative native-text PDFs covering all 5 years (2021-2025) x 3 subjects
REPRESENTATIVE_15_PAPERS: list[dict[str, Any]] = [
    # 2021 (2021-02-25 Shift 1 slices from verified 2021 Feb Official Bundle)
    {
        "paper_key": "2021_physics",
        "year": 2021,
        "exam_date": "2021-02-25",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2021/2021-02-25_shift-1_slices/JEE_Main_2021_25_Feb_1st_shift_Physics_slice.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2022/May/27/JEE-Main-February-2021-Official-Question-Papers_cp1xZN2.pdf",
        "source_note": "Extracted pages 156-180 (25 Feb Shift 1 Physics) from verified 2021 Feb Official Question Papers PDF",
    },
    {
        "paper_key": "2021_chemistry",
        "year": 2021,
        "exam_date": "2021-02-25",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2021/2021-02-25_shift-1_slices/JEE_Main_2021_25_Feb_1st_shift_Chemistry_slice.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2022/May/27/JEE-Main-February-2021-Official-Question-Papers_cp1xZN2.pdf",
        "source_note": "Extracted pages 181-204 (25 Feb Shift 1 Chemistry) from verified 2021 Feb Official Question Papers PDF",
    },
    {
        "paper_key": "2021_mathematics",
        "year": 2021,
        "exam_date": "2021-02-25",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2021/2021-02-25_shift-1_slices/JEE_Main_2021_25_Feb_1st_shift_Maths_slice.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2022/May/27/JEE-Main-February-2021-Official-Question-Papers_cp1xZN2.pdf",
        "source_note": "Extracted pages 205-228 (25 Feb Shift 1 Mathematics) from verified 2021 Feb Official Question Papers PDF",
    },
    # 2022 (2022-06-24 Shift 1 standalone verified subject PDFs)
    {
        "paper_key": "2022_physics",
        "year": 2022,
        "exam_date": "2022-06-24",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2022/2022-06-24_shift-1/JEE_Main_2022_24_June_1st_shift_Physics_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2022_24_June_1st_shift_Physics_Question_Paper.pdf",
        "source_note": "Verified standalone 2022-06-24 Shift 1 Physics PDF",
    },
    {
        "paper_key": "2022_chemistry",
        "year": 2022,
        "exam_date": "2022-06-24",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2022/2022-06-24_shift-1/JEE_Main_2022_24_June_1st_shift_Chemistry_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2022_24_June_1st_shift_Chemistry_Question_Paper.pdf",
        "source_note": "Verified standalone 2022-06-24 Shift 1 Chemistry PDF",
    },
    {
        "paper_key": "2022_mathematics",
        "year": 2022,
        "exam_date": "2022-06-24",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2022/2022-06-24_shift-1/JEE_Main_2022_24_June_1st_shift_Maths_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2022_24_June_1st_shift_Maths_Question_Paper.pdf",
        "source_note": "Verified standalone 2022-06-24 Shift 1 Mathematics PDF",
    },
    # 2023 (2023-04-10 Shift 1 standalone verified subject PDFs)
    {
        "paper_key": "2023_physics",
        "year": 2023,
        "exam_date": "2023-04-10",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2023/2023-04-10_shift-1/JEE_Main_2023_10_April_1st_shift_Physics_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2023_10_April_1st_shift_Physics_Question_Paper.pdf",
        "source_note": "Verified standalone 2023-04-10 Shift 1 Physics PDF",
    },
    {
        "paper_key": "2023_chemistry",
        "year": 2023,
        "exam_date": "2023-04-10",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2023/2023-04-10_shift-1/JEE_Main_2023_10_April_1st_shift_Chemistry_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2023_10_April_1st_shift_Chemistry_Question_Paper.pdf",
        "source_note": "Verified standalone 2023-04-10 Shift 1 Chemistry PDF",
    },
    {
        "paper_key": "2023_mathematics",
        "year": 2023,
        "exam_date": "2023-04-10",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2023/2023-04-10_shift-1/JEE_Main_2023_10_April_1st_shift_Maths_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2023_10_April_1st_shift_Maths_Question_Paper.pdf",
        "source_note": "Verified standalone 2023-04-10 Shift 1 Mathematics PDF",
    },
    # 2024 (2024-02-01 Shift 1 standalone verified subject PDFs)
    {
        "paper_key": "2024_physics",
        "year": 2024,
        "exam_date": "2024-02-01",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2024/2024-02-01_shift-1/JEE_Main_2024_1_Feb_1st_shift_Physics_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2024_1_Feb_1st_shift_Physics_Question_Paper.pdf",
        "source_note": "Verified standalone 2024-02-01 Shift 1 Physics PDF",
    },
    {
        "paper_key": "2024_chemistry",
        "year": 2024,
        "exam_date": "2024-02-01",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2024/2024-02-01_shift-1/JEE_Main_2024_1_Feb_1st_shift_Chemistry_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2024_1_Feb_1st_shift_Chemistry_Question_Paper.pdf",
        "source_note": "Verified standalone 2024-02-01 Shift 1 Chemistry PDF",
    },
    {
        "paper_key": "2024_mathematics",
        "year": 2024,
        "exam_date": "2024-02-01",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2024/2024-02-01_shift-1/JEE_Main_2024_1_Feb_1st_shift_Maths_Question_Paper.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2026/Jan/15/JEE_Main_2024_1_Feb_1st_shift_Maths_Question_Paper.pdf",
        "source_note": "Verified standalone 2024-02-01 Shift 1 Mathematics PDF",
    },
    # 2025 (2025-04-03 Shift 1 slices from verified 2025 April Session Official Question Paper Bundle)
    {
        "paper_key": "2025_physics",
        "year": 2025,
        "exam_date": "2025-04-03",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2025/2025-04-03_shift-1_slices/JEE_Main_2025_3_April_1st_shift_Physics_slice.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2025/May/9/JEE_Main_2025_-_April_Session_Question_Paper_with_Solution.pdf",
        "source_note": "Extracted pages 129-151 (3rd April Shift 1 Physics) from verified 2025 April Session Bundle",
    },
    {
        "paper_key": "2025_chemistry",
        "year": 2025,
        "exam_date": "2025-04-03",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2025/2025-04-03_shift-1_slices/JEE_Main_2025_3_April_1st_shift_Chemistry_slice.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2025/May/9/JEE_Main_2025_-_April_Session_Question_Paper_with_Solution.pdf",
        "source_note": "Extracted pages 152-172 (3rd April Shift 1 Chemistry) from verified 2025 April Session Bundle",
    },
    {
        "paper_key": "2025_mathematics",
        "year": 2025,
        "exam_date": "2025-04-03",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2025/2025-04-03_shift-1_slices/JEE_Main_2025_3_April_1st_shift_Maths_slice.pdf",
        "source_url": "https://cache.careers360.mobi/media/private/ebooks/pdf/2025/May/9/JEE_Main_2025_-_April_Session_Question_Paper_with_Solution.pdf",
        "source_note": "Extracted pages 173-196 (3rd April Shift 1 Mathematics) from verified 2025 April Session Bundle",
    },
]

_SCHEMA_GUIDE = """
IMPORTANT OUTPUT FORMAT FOR TRANSFORMATION:
Return a single JSON object with keys:
{
  "shared_contexts": [],
  "questions": [ ... ],
  "answer_keys": [],
  "uncertainty_flags": []
}
CRITICAL EXTRACTION RULES:
1. Leave "answer_keys" as an empty array [] (put each question's answer inside its own "answer" object).
2. Extract EVERY SINGLE numbered question (e.g. Q.1 through Q.30) belonging to the target paper/subject present in extracted_text.
3. NEVER skip a question because a formula, diagram, or option is missing or says '<!-- formula-not-decoded -->' — extract EVERY numbered question faithfully without fabricating missing text/numbers, include whatever options/answer/explanation exist, and list any missing elements in validation.issues.
4. If page 1 starts mid-solution from a preceding subject before the target subject header, skip only that spillover fragment.
Every item in "questions" MUST conform to question.schema.json with ONLY allowed properties:
- schema_version: "1.0.0"
- question_id: valid UUID v4 string
- context_id: null (or UUID in shared_contexts)
- exam_context: {"exam_category": "college_entrance", "exam_name": "jee-main", "exam_stage": "paper-1", "year": <int>, "shift": <str|null>, "paper_code": <str|null>, "section_name": "Section A"|"Section B", "question_number": "<str>", "internal_choice_group": null}
- taxonomy: {"subject": "Physics"|"Chemistry"|"Mathematics", "chapter": null, "micro_concepts": ["unclassified"]}
- question_type: one of ["mcq_single", "mcq_multiple", "numerical", "assertion_reason", "match_following", "multi_statement"]
- language: "en"
- content: {"stem": "<str>", "has_latex": <bool>}
- options: [{"label": "A", "text": "..."}, ...] (at least 2 items required for mcq_single/mcq_multiple/assertion_reason/match_following/multi_statement; omit for numerical)
- format_data: required for assertion_reason ({"assertion": ..., "reason": ...}), multi_statement ({"statements": [{"label": "I", "text": ...}, {"label": "II", "text": ...}]}), match_following ({"list_1_title": ..., "list_2_title": ..., "list_1": [{"key": "A", "text": ...}, ...], "list_2": [{"key": "I", "text": ...}, ...]})
- answer: {"is_dropped": false, "correct_option_labels": ["A"]} for MCQ OR {"is_dropped": false, "numerical": {"exact_value": <number>}} for numerical (omit correct_option_labels if unknown)
- explanation: optional {"solution_markdown": "<str>", "provenance": "subject_expert"|"official"}
- metadata: {"difficulty": "easy"|"medium"|"hard", "blooms_level": "remember"|"understand"|"apply"|"analyze"|"evaluate"|"create", "marking_scheme": {"positive_marks": 4, "negative_marks": 1}} (use negative_marks=0 for numerical)
- source_reference: {"raw_file_id": "<uuid>", "s3_bucket": "<str>", "s3_key": "<str>", "raw_sha256": "<64-hex>", "page_number": <int>}
- validation: {"status": "unverified", "confidence_score": <0..1>, "issues": [<str>]}
"""


def _is_valid_uuid(val: Any) -> bool:
    try:
        uuid.UUID(str(val))
        return True
    except Exception:
        return False


def _normalize_transformer_json(raw_text: str) -> str:
    data = json.loads(raw_text)
    if isinstance(data, list):
        data = {
            "shared_contexts": [],
            "questions": data,
            "answer_keys": [],
            "uncertainty_flags": ["Gemini returned top-level array; wrapped into object."],
        }
    if isinstance(data, dict):
        seen_ids: set[str] = set()
        for q in data.get("questions") or []:
            if isinstance(q, dict):
                qid = str(q.get("question_id") or "")
                if not _is_valid_uuid(qid) or qid in seen_ids:
                    qid = str(uuid.uuid4())
                    q["question_id"] = qid
                seen_ids.add(qid)
    return json.dumps(data, ensure_ascii=False)


class ResilientQuotaAwareGeminiAdapter:
    """Client adapter using fast flash-lite models with explicit HTTP timeouts and quota tracking."""

    FAST_MODELS = [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]

    def __init__(self, api_key: str) -> None:
        self._client = genai.Client(
            api_key=api_key,
            http_options=genai_types.HttpOptions(timeout=90000),
        )
        self.models = self
        self._exhausted_daily: set[str] = set()

    def generate_content(
        self, *, model: str, contents: Any, config: dict[str, Any] | None = None
    ) -> Any:
        is_tx = (
            isinstance(contents, str)
            and "Question Structuring & Transformation Agent" in contents
        )
        eff_contents = f"{contents}\n\n{_SCHEMA_GUIDE}" if is_tx else contents
        eff_config = dict(config or {})
        if is_tx:
            eff_config["max_output_tokens"] = 65536

        ordered = [m for m in self.FAST_MODELS if m not in self._exhausted_daily]
        if is_tx and "gemini-4-hydrogen" not in self._exhausted_daily:
            ordered.append("gemini-4-hydrogen")
        if not ordered:
            raise RuntimeError("All configured Gemini models have exhausted their daily quota.")

        last_err: Exception | None = None
        for cm in ordered:
            for attempt in range(2):
                try:
                    t0 = time.time()
                    resp = self._client.models.generate_content(
                        model=cm, contents=eff_contents, config=eff_config
                    )
                    if is_tx:
                        print(f"    -> Transform succeeded with {cm} in {time.time()-t0:.1f}s", flush=True)
                    if is_tx and getattr(resp, "text", None):
                        return SimpleNamespace(
                            text=_normalize_transformer_json(resp.text),
                            parsed=getattr(resp, "parsed", None),
                        )
                    return resp
                except Exception as exc:
                    last_err = exc
                    msg = str(exc)
                    print(f"    -> Gemini {cm} attempt {attempt+1} error: {msg[:110]}", flush=True)
                    if "GenerateRequestsPerDay" in msg or ("RESOURCE_EXHAUSTED" in msg and "PerDay" in msg):
                        self._exhausted_daily.add(cm)
                        break
                    if "429" in msg:
                        time.sleep(3.5 * (attempt + 1))
                    else:
                        time.sleep(1.5 * (attempt + 1))
        assert last_err is not None
        raise last_err


def _dispatch_worker(spec: dict[str, Any]) -> tuple[str, float, str]:
    """Worker process for Stage 1 (Magika + Docling via ParserDispatcher)."""
    key = spec["paper_key"]
    disp_cache = CACHE_DIR / f"{key}_dispatched.json"
    if disp_cache.exists():
        return key, 0.0, "cached"
    pdf_path = BACKEND_DIR / spec["local_path"]
    t0 = time.time()
    dispatcher = ParserDispatcher()
    res = dispatcher.dispatch_file_bytes(pdf_path.read_bytes(), filename=pdf_path.name)
    disp_cache.write_text(res.model_dump_json(), encoding="utf-8")
    return key, round(time.time() - t0, 1), f"{res.route_taken}:{res.status}:pages={res.page_count}:chars={len(res.extracted_text or '')}"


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
            issues.append(f"Correct option label {corr} not in available options {sorted(labels)}.")
    elif q_type == "numerical":
        num = ans.get("numerical") or {}
        if not ans.get("is_dropped") and num.get("exact_value") is None and (
            num.get("min_value") is None or num.get("max_value") is None
        ):
            issues.append("Missing numerical answer value.")

    return (len(issues) == 0), issues


def _classify_mapped_question_dryrun(
    tax_service: TaxonomyEnrichmentService,
    mq: Any,
    subject_name: str,
) -> dict[str, Any]:
    """Run TaxonomyEnrichmentService._classify_single_question in-memory without touching Supabase."""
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

    proposal = tax_service._classify_single_question(
        q_model=q_model,
        subject_name=subject_name,
        q_num=mq.question_number,
        options=opts,
        explanations=exps,
    )
    return {
        "question_number": mq.question_number,
        "proposed_chapter": proposal.proposed_chapter,
        "proposed_micro_concepts": proposal.proposed_micro_concepts,
        "confidence": proposal.confidence,
        "classification_method": proposal.classification_method,
        "requires_human_review": proposal.requires_human_review,
        "status": proposal.status,
        "matched_signals": proposal.matched_signals,
    }


def _load_existing_db_state() -> dict[str, Any]:
    """Read-only inspection of live Supabase for duplicate detection and exam associations."""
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
        existing_papers = [
            {"paper_id": str(pid), "title": title, "exam_code": code, "year": yr}
            for pid, title, code, yr in session.execute(
                select(ExamPaper.paper_id, ExamPaper.title, Exam.code, ExamSession.exam_year)
                .join(ExamSession, ExamPaper.session_id == ExamSession.session_id)
                .join(Exam, ExamSession.exam_id == Exam.exam_id)
            ).all()
        ]
    return {
        "stored_file_sha256s": stored_hashes,
        "question_content_hashes": q_hashes,
        "existing_papers": existing_papers,
    }


def main() -> int:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    raw_key = (settings.gemini_api_key or "").strip()
    if not raw_key:
        print("ERROR: GEMINI_API_KEY is not configured.")
        return 1

    # Stage 1: Parallel Magika + Docling dispatch across 4 worker processes
    print("=== STAGE 1: MAGIKA + DOCLING DISPATCH (4 WORKERS) ===", flush=True)
    t_stage1 = time.time()
    pending_disp = [s for s in REPRESENTATIVE_15_PAPERS if not (CACHE_DIR / f"{s['paper_key']}_dispatched.json").exists()]
    if pending_disp:
        with ProcessPoolExecutor(max_workers=4) as pool:
            futs = {pool.submit(_dispatch_worker, spec): spec["paper_key"] for spec in pending_disp}
            for fut in as_completed(futs):
                k, dt, info = fut.result()
                print(f"  [DOCLING] {k:18s} -> {dt:5.1f}s | {info}", flush=True)
    print(f"=== STAGE 1 COMPLETE in {time.time()-t_stage1:.1f}s ===", flush=True)

    # Stage 2: Gemini Transformation + Schema Validation + Critic/Solver + Taxonomy Enrichment
    print("\n=== STAGE 2: TRANSFORMATION + SCHEMA VALIDATION + CRITIC + TAXONOMY ===", flush=True)
    adapter = ResilientQuotaAwareGeminiAdapter(raw_key)
    agent = DataExtractionAgent(
        transformer=QuestionTransformationAgent(
            api_key=raw_key, model_name="gemini-3.5-flash-lite", genai_client=adapter
        ),
        critic=CriticSolverAgent(
            api_key=raw_key, model_name="gemini-3.5-flash-lite", genai_client=adapter, max_retries=1
        ),
    )
    mapper = ExtractionDatabaseMapper()
    tax_service = TaxonomyEnrichmentService(
        min_confidence=0.75,
        api_key=raw_key,
        model_name="gemini-3.5-flash-lite",
        genai_client=adapter,
        enable_gemini_fallback=True,
    )

    db_state = _load_existing_db_state()
    seen_batch_file_shas: dict[str, str] = {}
    seen_batch_q_hashes: dict[str, str] = {}
    paper_reports: list[dict[str, Any]] = []

    for idx, spec in enumerate(REPRESENTATIVE_15_PAPERS, start=1):
        key = spec["paper_key"]
        cache_file = CACHE_DIR / f"{key}.json"
        disp_cache = CACHE_DIR / f"{key}_dispatched.json"
        pdf_path = BACKEND_DIR / spec["local_path"]

        raw_bytes = pdf_path.read_bytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()

        if cache_file.exists():
            print(f"[{idx:02d}/15] Loading cached Stage 2 result for {key}...", flush=True)
            rep = json.loads(cache_file.read_text(encoding="utf-8"))
            for q_detail in rep["question_details"]:
                ch = q_detail["content_hash"]
                q_detail["duplicate_in_live_supabase"] = ch in db_state["question_content_hashes"]
                q_detail["duplicate_in_dryrun_batch"] = ch in seen_batch_q_hashes
                if ch not in seen_batch_q_hashes:
                    seen_batch_q_hashes[ch] = f"{key}:Q{q_detail['question_number']}"
            paper_reports.append(rep)
            continue

        print(f"[{idx:02d}/15] Processing {key} ({pdf_path.name})...", flush=True)
        t0 = time.time()
        dispatched = DispatchedResourceResult.model_validate_json(disp_cache.read_text(encoding="utf-8"))

        caller_meta = TransformationMetadataInput(
            raw_file_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:dryrun:{sha}")),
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

        extraction_res = agent.extract_from_dispatched(
            extraction=dispatched,
            caller_metadata=caller_meta,
            run_critic=True,
        )

        mapped_bundle = mapper.map_result(extraction_res)
        critic_by_qid = {v.question_id: v for v in extraction_res.critic_verifications}

        question_details: list[dict[str, Any]] = []
        tax_stats = Counter()
        critic_stats = Counter()
        ans_opt_valid_count = 0
        ans_opt_issue_count = 0
        dup_live_count = 0
        dup_batch_count = 0
        chapter_counts = Counter()
        concept_counts = Counter()

        raw_q_by_num = {
            str((q.get("exam_context") or {}).get("question_number") or i): q
            for i, q in enumerate(extraction_res.questions, start=1)
        }

        for mq in mapped_bundle.questions:
            raw_q = raw_q_by_num.get(mq.question_number, {})
            ao_ok, ao_issues = _validate_options_and_answer(raw_q)
            if ao_ok:
                ans_opt_valid_count += 1
            else:
                ans_opt_issue_count += 1

            c_res = critic_by_qid.get(str(mq.question_id))
            c_status = c_res.verification_status if c_res else "not_run"
            critic_stats[c_status] += 1

            tax_prop = _classify_mapped_question_dryrun(tax_service, mq, spec["subject"])
            tax_stats[tax_prop["status"]] += 1
            if tax_prop["proposed_chapter"]:
                chapter_counts[tax_prop["proposed_chapter"]] += 1
            for mc in tax_prop["proposed_micro_concepts"]:
                concept_counts[mc] += 1

            is_dup_live = mq.content_hash in db_state["question_content_hashes"]
            is_dup_batch = mq.content_hash in seen_batch_q_hashes
            if is_dup_live:
                dup_live_count += 1
            if is_dup_batch:
                dup_batch_count += 1
            else:
                seen_batch_q_hashes[mq.content_hash] = f"{key}:Q{mq.question_number}"

            question_details.append({
                "question_number": mq.question_number,
                "question_type": mq.question_type,
                "subject": spec["subject"],
                "content_hash": mq.content_hash,
                "option_count": len(mq.options),
                "answer_option_valid": ao_ok,
                "answer_option_issues": ao_issues,
                "critic_status": c_status,
                "critic_requires_human_review": c_res.requires_human_review if c_res else True,
                "critic_issues": c_res.identified_issues if c_res else [],
                "proposed_chapter": tax_prop["proposed_chapter"],
                "proposed_micro_concepts": tax_prop["proposed_micro_concepts"],
                "taxonomy_confidence": tax_prop["confidence"],
                "taxonomy_method": tax_prop["classification_method"],
                "taxonomy_status": tax_prop["status"],
                "duplicate_in_live_supabase": is_dup_live,
                "duplicate_in_dryrun_batch": is_dup_batch,
            })

        file_dup_live = sha in db_state["stored_file_sha256s"]
        file_dup_batch = sha in seen_batch_file_shas
        if not file_dup_batch:
            seen_batch_file_shas[sha] = key

        rejected_count = len(extraction_res.rejected_items)
        valid_q_count = len(mapped_bundle.questions)
        incomplete_count = critic_stats.get("incomplete", 0)
        unclassified_count = tax_stats.get("requires_human_review", 0)

        needs_ocr_or_manual_review = (
            valid_q_count == 0
            or incomplete_count > (valid_q_count * 0.25)
            or rejected_count > 0
            or unclassified_count > 0
        )

        dt = round(time.time() - t0, 1)
        rep = {
            "paper_key": key,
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
                "extracted_metadata_year": extraction_res.metadata_result.year,
                "extracted_metadata_subject": extraction_res.metadata_result.subject,
            },
            "pipeline_execution": {
                "route_taken": extraction_res.route_taken,
                "extraction_mode": extraction_res.extraction_mode,
                "extraction_status": extraction_res.status,
                "elapsed_seconds": dt,
                "warnings": extraction_res.warnings,
                "errors": extraction_res.errors,
                "uncertainty_flags": extraction_res.uncertainty_flags,
            },
            "counts": {
                "extracted_valid_schema_questions": valid_q_count,
                "schema_validation_failures": rejected_count,
                "answer_option_valid_count": ans_opt_valid_count,
                "answer_option_issue_count": ans_opt_issue_count,
                "critic_statuses": dict(critic_stats),
                "taxonomy_statuses": dict(tax_stats),
                "classified_questions": tax_stats.get("proposed", 0),
                "unclassified_questions": unclassified_count,
                "duplicate_files_in_supabase": int(file_dup_live),
                "duplicate_files_in_batch": int(file_dup_batch),
                "duplicate_questions_in_supabase": dup_live_count,
                "duplicate_questions_in_batch": dup_batch_count,
            },
            "taxonomy_distribution": {
                "chapters": dict(chapter_counts),
                "micro_concepts": dict(concept_counts),
            },
            "readiness": {
                "ready_for_clean_ingestion": not needs_ocr_or_manual_review,
                "requires_ocr_or_manual_review": needs_ocr_or_manual_review,
                "readiness_reason": (
                    "Clean extraction, schema validation, Critic verification, and taxonomy mapping."
                    if not needs_ocr_or_manual_review
                    else f"Contains {incomplete_count} Critic-incomplete (undecoded PDF formulas/diagrams), {rejected_count} schema-rejected, and {unclassified_count} unclassified items."
                ),
            },
            "schema_validation_failure_details": [
                {
                    "item_kind": r.item_kind,
                    "item_index": r.item_index,
                    "question_number": r.question_number,
                    "errors": r.errors,
                }
                for r in extraction_res.rejected_items
            ],
            "question_details": question_details,
        }

        cache_file.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
        paper_reports.append(rep)
        print(
            f"[{idx:02d}/15] DONE {key} in {dt}s | valid={valid_q_count}, rejected={rejected_count}, "
            f"critic={dict(critic_stats)}, tax={dict(tax_stats)}",
            flush=True,
        )

    # Summarize manifest non-native-text PDFs as pending_ocr (do NOT run OCR on them!)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    pending_ocr_papers = []
    other_native_papers = []
    rep_paths = {s["local_path"] for s in REPRESENTATIVE_15_PAPERS}
    for vp in manifest["verified_pdfs"]:
        fmt = vp.get("content_format")
        if fmt in {
            "official_nta_metadata_text_with_embedded_question_images",
            "scanned_image_pdf_requires_ocr",
        }:
            pending_ocr_papers.append({
                "year": vp["year"],
                "exam_date": vp["exam_date"],
                "shift": vp["shift"],
                "filename": vp["filename"],
                "content_format": fmt,
                "status": "pending_ocr",
            })
        elif vp["local_path"] not in rep_paths:
            other_native_papers.append({
                "year": vp["year"],
                "exam_date": vp["exam_date"],
                "shift": vp["shift"],
                "subject_scope": vp["subject_scope"],
                "filename": vp["filename"],
                "status": "deferred_non_representative_native_text",
            })

    year_subject_counts: dict[str, dict[str, int]] = {}
    total_valid = 0
    total_rejected = 0
    total_classified = 0
    total_unclassified = 0
    total_critic = Counter()
    total_dup_q_live = 0
    total_dup_q_batch = 0
    ready_papers = []
    review_or_ocr_papers = []

    for rep in paper_reports:
        yr = str(rep["metadata"]["year"])
        subj = rep["metadata"]["subject"]
        c = rep["counts"]
        year_subject_counts.setdefault(yr, {})[subj] = c["extracted_valid_schema_questions"]
        total_valid += c["extracted_valid_schema_questions"]
        total_rejected += c["schema_validation_failures"]
        total_classified += c["classified_questions"]
        total_unclassified += c["unclassified_questions"]
        total_dup_q_live += c["duplicate_questions_in_supabase"]
        total_dup_q_batch += c["duplicate_questions_in_batch"]
        for k, v in c["critic_statuses"].items():
            total_critic[k] += v
        if rep["readiness"]["ready_for_clean_ingestion"]:
            ready_papers.append(rep["paper_key"])
        else:
            review_or_ocr_papers.append(rep["paper_key"])

    final_report = {
        "report_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dry_run_only": True,
        "live_database_writes": 0,
        "existing_supabase_state": {
            "existing_papers": db_state["existing_papers"],
            "existing_stored_files_count": len(db_state["stored_file_sha256s"]),
            "existing_questions_count": len(db_state["question_content_hashes"]),
        },
        "aggregate_summary": {
            "representative_pdfs_processed": len(paper_reports),
            "year_wise_and_subject_wise_valid_counts": year_subject_counts,
            "total_valid_questions_extracted": total_valid,
            "total_schema_validation_failures": total_rejected,
            "total_classified_questions": total_classified,
            "total_unclassified_questions": total_unclassified,
            "total_critic_statuses": dict(total_critic),
            "duplicate_questions_vs_supabase": total_dup_q_live,
            "duplicate_questions_within_batch": total_dup_q_batch,
            "papers_ready_for_clean_ingestion": ready_papers,
            "papers_requiring_ocr_or_manual_review": review_or_ocr_papers,
            "pending_ocr_embedded_image_pdfs_count": len(pending_ocr_papers),
            "deferred_native_text_pdfs_count": len(other_native_papers),
        },
        "per_paper_reports": paper_reports,
        "pending_ocr_papers": pending_ocr_papers,
    }

    REPORT_PATH.write_text(json.dumps(final_report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== PHASE 3 DRY-RUN COMPLETE (ZERO DB WRITES) ===")
    print(json.dumps(final_report["aggregate_summary"], indent=2))
    print(f"Full report saved to: {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
