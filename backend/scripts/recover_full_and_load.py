"""Reusable Recovery & Validation Pipeline producing complete DataExtractionResult bundles.

Transforms cached Stage 1 `*_dispatched.json` outputs into full `DataExtractionResult` JSON
bundles containing question stems, options, answers, explanations, marking schemes, Critic/Solver
verifications, and canonical taxonomy mappings compatible with `ExtractionDatabaseLoader`.

Safety defaults:
- Strictly non-destructive: saves outputs in `sample_data/jee_main_papers/phase3_full_bundles/`
  without overwriting `phase3_dryrun_cache/` or `phase3_recovery_cache/`.
- Resumable at chunk and paper level (`chunks/<paper_key>/chunk_<idx>.json`).
- Offline-testable via dependency-injected `genai_client` without calling Gemini or Supabase.
"""

from __future__ import annotations

import argparse
from collections import Counter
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

from app.core.config import get_settings
from app.ingestion.critic import CriticSolverAgent, CriticVerificationResult
from app.ingestion.dispatcher import DispatchedResourceResult
from app.ingestion.extraction.metadata_extractor import DeterministicMetadataExtractor
from app.ingestion.extraction.schemas import DataExtractionResult, MetadataExtractionResult
from app.ingestion.transformers import (
    QuestionTransformationAgent,
    SEPPSchemaValidator,
    TransformationMetadataInput,
    TransformationResult,
    ValidationFailureRecord,
    get_schema_validator,
)
from app.models.exam_data import Question, QuestionExplanation, QuestionOption
from app.services.exam_data_service import ExtractionDatabaseMapper
from app.services.taxonomy_enrichment_service import (
    QuestionTaxonomyProposal,
    TaxonomyEnrichmentService,
)

PAPERS_DIR = BACKEND_DIR / "sample_data" / "jee_main_papers"
DISPATCH_CACHE_DIR = PAPERS_DIR / "phase3_dryrun_cache"
FULL_BUNDLES_DIR = PAPERS_DIR / "phase3_full_bundles"
CHUNKS_DIR = FULL_BUNDLES_DIR / "chunks"
SUMMARY_REPORT_PATH = FULL_BUNDLES_DIR / "full_recovery_summary.json"

# Clean canonical specs matching the 15 cached Stage 1 representative papers (decoupled from old runner scripts)
PAPER_SPECS: dict[str, dict[str, Any]] = {
    "2021_physics": {
        "paper_key": "2021_physics",
        "year": 2021,
        "exam_date": "2021-02-25",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2021/2021-02-25_shift-1_slices/JEE_Main_2021_25_Feb_1st_shift_Physics_slice.pdf",
    },
    "2021_chemistry": {
        "paper_key": "2021_chemistry",
        "year": 2021,
        "exam_date": "2021-02-25",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2021/2021-02-25_shift-1_slices/JEE_Main_2021_25_Feb_1st_shift_Chemistry_slice.pdf",
    },
    "2021_mathematics": {
        "paper_key": "2021_mathematics",
        "year": 2021,
        "exam_date": "2021-02-25",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2021/2021-02-25_shift-1_slices/JEE_Main_2021_25_Feb_1st_shift_Maths_slice.pdf",
    },
    "2022_physics": {
        "paper_key": "2022_physics",
        "year": 2022,
        "exam_date": "2022-06-24",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2022/2022-06-24_shift-1/JEE_Main_2022_24_June_1st_shift_Physics_Question_Paper.pdf",
    },
    "2022_chemistry": {
        "paper_key": "2022_chemistry",
        "year": 2022,
        "exam_date": "2022-06-24",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2022/2022-06-24_shift-1/JEE_Main_2022_24_June_1st_shift_Chemistry_Question_Paper.pdf",
    },
    "2022_mathematics": {
        "paper_key": "2022_mathematics",
        "year": 2022,
        "exam_date": "2022-06-24",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2022/2022-06-24_shift-1/JEE_Main_2022_24_June_1st_shift_Maths_Question_Paper.pdf",
    },
    "2023_physics": {
        "paper_key": "2023_physics",
        "year": 2023,
        "exam_date": "2023-04-10",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2023/2023-04-10_shift-1/JEE_Main_2023_10_April_1st_shift_Physics_Question_Paper.pdf",
    },
    "2023_chemistry": {
        "paper_key": "2023_chemistry",
        "year": 2023,
        "exam_date": "2023-04-10",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2023/2023-04-10_shift-1/JEE_Main_2023_10_April_1st_shift_Chemistry_Question_Paper.pdf",
    },
    "2023_mathematics": {
        "paper_key": "2023_mathematics",
        "year": 2023,
        "exam_date": "2023-04-10",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2023/2023-04-10_shift-1/JEE_Main_2023_10_April_1st_shift_Maths_Question_Paper.pdf",
    },
    "2024_physics": {
        "paper_key": "2024_physics",
        "year": 2024,
        "exam_date": "2024-02-01",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2024/2024-02-01_shift-1/JEE_Main_2024_1_Feb_1st_shift_Physics_Question_Paper.pdf",
    },
    "2024_chemistry": {
        "paper_key": "2024_chemistry",
        "year": 2024,
        "exam_date": "2024-02-01",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2024/2024-02-01_shift-1/JEE_Main_2024_1_Feb_1st_shift_Chemistry_Question_Paper.pdf",
    },
    "2024_mathematics": {
        "paper_key": "2024_mathematics",
        "year": 2024,
        "exam_date": "2024-02-01",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2024/2024-02-01_shift-1/JEE_Main_2024_1_Feb_1st_shift_Maths_Question_Paper.pdf",
    },
    "2025_physics": {
        "paper_key": "2025_physics",
        "year": 2025,
        "exam_date": "2025-04-03",
        "shift": "shift-1",
        "subject": "Physics",
        "local_path": "sample_data/jee_main_papers/2025/2025-04-03_shift-1_slices/JEE_Main_2025_3_April_1st_shift_Physics_slice.pdf",
    },
    "2025_chemistry": {
        "paper_key": "2025_chemistry",
        "year": 2025,
        "exam_date": "2025-04-03",
        "shift": "shift-1",
        "subject": "Chemistry",
        "local_path": "sample_data/jee_main_papers/2025/2025-04-03_shift-1_slices/JEE_Main_2025_3_April_1st_shift_Chemistry_slice.pdf",
    },
    "2025_mathematics": {
        "paper_key": "2025_mathematics",
        "year": 2025,
        "exam_date": "2025-04-03",
        "shift": "shift-1",
        "subject": "Mathematics",
        "local_path": "sample_data/jee_main_papers/2025/2025-04-03_shift-1_slices/JEE_Main_2025_3_April_1st_shift_Maths_slice.pdf",
    },
}

DEFAULT_PILOT_PAPERS = ["2024_chemistry", "2023_physics", "2021_physics"]

# Strict schema instructions matching docs/database/processed-data/schemas/question.schema.json
STRICT_SCHEMA_GUIDE = """
IMPORTANT OUTPUT FORMAT FOR TRANSFORMATION:
Return a single JSON object (NOT a top-level array) with these exact keys:
{
  "shared_contexts": [],
  "questions": [ ... ],
  "answer_keys": [],
  "uncertainty_flags": []
}
STRICT EXTRACTION RULES:
1. Leave "answer_keys" as [] and put each question's answer directly inside its own "answer" object.
2. Extract EVERY numbered question visible in this text chunk (skip only a trailing answer/solution fragment at the very top belonging to an earlier question or preceding subject whose stem is absent).
3. NEVER invent missing formulas, numbers, options, answers, or explanations!
4. If '<!-- formula-not-decoded -->' or blank equation gaps appear, copy only genuinely present text, omit empty "explanation", and log missing pieces in "validation.issues".
5. Map `Option 1`, `Option 2`, `Option 3`, `Option 4` in source text to option labels `"A"`, `"B"`, `"C"`, `"D"` cleanly, and map `"Correct Answer"` matching option text to its corresponding label `["A"]`..`["D"]`.
Every item in "questions" MUST conform to question.schema.json with ONLY these allowed properties:
- schema_version: "1.0.0"
- question_id: valid UUID v4 string
- context_id: null (or UUID matching shared_contexts)
- exam_context: {"exam_category": "college_entrance", "exam_name": "jee-main", "exam_stage": "paper-1", "year": <int>, "shift": <str|null>, "paper_code": <str|null>, "section_name": "Section A"|"Section B", "question_number": "<str>", "internal_choice_group": null}
- taxonomy: {"subject": "Physics"|"Chemistry"|"Mathematics", "chapter": null, "micro_concepts": ["unclassified"]}
- question_type: one of ["mcq_single", "mcq_multiple", "numerical", "assertion_reason", "match_following", "multi_statement"]
- language: "en"
- content: {"stem": "<non-empty str>", "has_latex": <bool>}
- options: [{"label": "A", "text": "..."}, ...] (required for mcq_single/mcq_multiple/assertion_reason/match_following/multi_statement; omit for numerical)
- format_data: required for assertion_reason ({"assertion": ..., "reason": ...}), multi_statement ({"statements": [{"label": "I", "text": ...}, {"label": "II", "text": ...}]}), match_following ({"match_columns": {"list_1_title": "List I", "list_2_title": "List II", "list_1": [{"key": "A", "text": ...}], "list_2": [{"key": "I", "text": ...}]}})
- answer: {"is_dropped": false, "correct_option_labels": ["A"]} for MCQ OR {"is_dropped": false, "numerical": {"exact_value": <number>}} for numerical (omit correct_option_labels if unknown)
- explanation: OMIT if empty; otherwise {"solution_markdown": "<non-empty str>", "provenance": "subject_expert"|"official"}
- metadata: {"difficulty": "easy"|"medium"|"hard", "blooms_level": "remember"|"understand"|"apply"|"analyze"|"evaluate"|"create", "marking_scheme": {"positive_marks": 4, "negative_marks": 1}} (use negative_marks=0 for numerical)
- source_reference: {"raw_file_id": "<uuid>", "s3_bucket": "<str>", "s3_key": "<str>", "raw_sha256": "<64-hex>", "page_number": <int>=1+}
- validation: {"status": "unverified", "confidence_score": <0..1>, "issues": [<str>]}
"""


def _is_valid_uuid(val: Any) -> bool:
    try:
        uuid.UUID(str(val))
        return True
    except Exception:
        return False


def _strip_json_fences(raw_text: str) -> str:
    txt = raw_text.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return txt


def normalize_transformer_json(raw_text: str) -> str:
    """Normalize top-level JSON shape and strip empty optional fields without inventing content."""
    data = json.loads(_strip_json_fences(raw_text))
    if isinstance(data, list):
        data = {
            "shared_contexts": [],
            "questions": data,
            "answer_keys": [],
            "uncertainty_flags": ["Gemini returned top-level array; wrapped into bundle object."],
        }
    if not isinstance(data, dict):
        return raw_text

    # Answers live inside each question object during chunked extraction
    data.setdefault("shared_contexts", [])
    data.setdefault("uncertainty_flags", [])
    if not isinstance(data.get("answer_keys"), list):
        data["answer_keys"] = []

    seen_ids: set[str] = set()
    cleaned_questions: list[dict[str, Any]] = []
    for q in data.get("questions") or []:
        if not isinstance(q, dict):
            continue
        qid = str(q.get("question_id") or "")
        if not _is_valid_uuid(qid) or qid in seen_ids:
            qid = str(uuid.uuid4())
            q["question_id"] = qid
        seen_ids.add(qid)

        # Strip empty optional explanation instead of fabricating text
        exp = q.get("explanation")
        if isinstance(exp, dict) and not str(exp.get("solution_markdown") or "").strip():
            q.pop("explanation", None)

        # Strip empty correct_option_labels array while flagging missing answer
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

        cleaned_questions.append(q)

    data["questions"] = cleaned_questions
    return json.dumps(data, ensure_ascii=False)


class GeminiBudgetExceededError(RuntimeError):
    """Raised when the configured maximum Gemini outbound request cap has been reached."""


def _infer_stage_from_prompt(contents: Any) -> str:
    if not isinstance(contents, str):
        return "other"
    if "Question Structuring & Transformation Agent" in contents:
        return "transformation"
    if "Independent Critic/Solver Agent" in contents:
        return "critic"
    if "Canonical JEE Main Taxonomy Classifier" in contents:
        return "taxonomy"
    return "other"


class SettingsDrivenGeminiAdapter:
    """Client wrapper enforcing model selection, bounded retries, and strict request budget."""

    def __init__(
        self,
        api_key: str | None = None,
        primary_model: str | None = None,
        fallback_models: list[str] | None = None,
        underlying_client: Any | None = None,
        timeout_ms: int = 45000,
        max_gemini_requests: int | None = None,
        attempts_per_model: int = 2,
    ) -> None:
        settings = get_settings()
        eff_key = api_key if api_key is not None else (settings.gemini_api_key or "").strip()
        self.primary_model = primary_model or settings.gemini_model
        configured_fallbacks = (
            list(fallback_models)
            if fallback_models is not None
            else list(settings.gemini_fallback_models)
        )
        ordered = [self.primary_model]
        for m in configured_fallbacks:
            if m and m not in ordered:
                ordered.append(m)
        self.candidate_models = ordered
        self.max_gemini_requests = max_gemini_requests
        self.attempts_per_model = max(1, attempts_per_model)

        if underlying_client is not None:
            self._client = underlying_client
        else:
            if not eff_key:
                raise RuntimeError("GEMINI_API_KEY is required when no client mock is supplied.")
            self._client = genai.Client(
                api_key=eff_key,
                http_options=genai_types.HttpOptions(timeout=timeout_ms),
            )
        self.models = self
        self._lock = threading.Lock()
        self._exhausted_daily: set[str] = set()
        self.requests_used: int = 0
        self.request_log: list[dict[str, Any]] = []

    def remaining_requests(self) -> int | None:
        """Return remaining allowed outbound Gemini requests, or None if unbounded."""
        if self.max_gemini_requests is None:
            return None
        with self._lock:
            return max(0, self.max_gemini_requests - self.requests_used)

    def _acquire_request_slot(self) -> int:
        with self._lock:
            if (
                self.max_gemini_requests is not None
                and self.requests_used >= self.max_gemini_requests
            ):
                raise GeminiBudgetExceededError(
                    f"Gemini request budget exhausted ({self.requests_used}/{self.max_gemini_requests})."
                )
            self.requests_used += 1
            return self.requests_used

    def generate_content(
        self, *, model: str, contents: Any, config: dict[str, Any] | None = None
    ) -> Any:
        stage = _infer_stage_from_prompt(contents)
        is_tx = stage == "transformation"
        eff_contents = f"{contents}\n\n{STRICT_SCHEMA_GUIDE}" if is_tx else contents
        eff_config = dict(config or {})
        if is_tx and "max_output_tokens" not in eff_config:
            eff_config["max_output_tokens"] = 32768

        with self._lock:
            candidates = [model] + [m for m in self.candidate_models if m != model]
            ordered = [m for m in candidates if m not in self._exhausted_daily]

        if not ordered:
            raise RuntimeError("All configured Gemini models exhausted daily quota.")

        last_err: Exception | None = None
        for cm in ordered:
            for attempt in range(self.attempts_per_model):
                req_idx = self._acquire_request_slot()
                t0 = time.perf_counter()
                try:
                    resp = self._client.models.generate_content(
                        model=cm, contents=eff_contents, config=eff_config
                    )
                    dur_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    with self._lock:
                        self.request_log.append(
                            {
                                "request_index": req_idx,
                                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                                "stage": stage,
                                "model": cm,
                                "attempt": attempt + 1,
                                "status": "success",
                                "duration_ms": dur_ms,
                                "error": None,
                            }
                        )
                    if is_tx and getattr(resp, "text", None):
                        return SimpleNamespace(
                            text=normalize_transformer_json(resp.text),
                            parsed=getattr(resp, "parsed", None),
                        )
                    return resp
                except GeminiBudgetExceededError:
                    raise
                except Exception as exc:
                    dur_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    last_err = exc
                    msg = str(exc)
                    with self._lock:
                        self.request_log.append(
                            {
                                "request_index": req_idx,
                                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                                "stage": stage,
                                "model": cm,
                                "attempt": attempt + 1,
                                "status": "error",
                                "duration_ms": dur_ms,
                                "error": f"{exc.__class__.__name__}: {msg[:240]}",
                            }
                        )
                    if "GenerateRequestsPerDay" in msg or (
                        "RESOURCE_EXHAUSTED" in msg and "PerDay" in msg
                    ):
                        with self._lock:
                            self._exhausted_daily.add(cm)
                        break
                    if "404" in msg or "NOT_FOUND" in msg:
                        with self._lock:
                            self._exhausted_daily.add(cm)
                        break
                    if "INVALID_ARGUMENT" in msg:
                        break
                    if (
                        self.max_gemini_requests is not None
                        and self.requests_used >= self.max_gemini_requests
                    ):
                        raise GeminiBudgetExceededError(
                            f"Gemini request budget reached ({self.requests_used}/{self.max_gemini_requests}) after error: {msg[:180]}"
                        ) from exc
                    if attempt + 1 < self.attempts_per_model:
                        time.sleep(2.0 if "429" in msg else 1.0)
        assert last_err is not None
        raise last_err


def build_page_chunks(
    extraction: DispatchedResourceResult, pages_per_chunk: int = 8
) -> list[tuple[int, int, str]]:
    """Split cached Docling/OCR page objects into annotated `[PAGE N]` chunks."""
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


def _compute_content_hash(stem: str, options: list[dict[str, Any]]) -> str:
    import re

    norm_stem = re.sub(r"\s+", " ", stem.strip().lower())
    norm_opts = "|".join(
        f"{str(o.get('label', '')).strip().upper()}:{re.sub(r'\s+', ' ', str(o.get('text', '')).strip().lower())}"
        for o in options
    )
    return hashlib.sha256(f"{norm_stem}||{norm_opts}".encode("utf-8")).hexdigest()


def _apply_taxonomy_classification(
    question_dict: dict[str, Any],
    critic_result: CriticVerificationResult | None,
    tax_service: TaxonomyEnrichmentService,
) -> QuestionTaxonomyProposal:
    """Classify a validated question dict in-memory using TaxonomyEnrichmentService."""
    q_uuid = uuid.UUID(str(question_dict["question_id"]))
    content = question_dict.get("content") or {}
    stem = str(content.get("stem") or "")
    raw_opts = list(question_dict.get("options") or [])
    q_type = str(question_dict.get("question_type") or "mcq_single")
    ec = question_dict.get("exam_context") or {}
    q_num = str(ec.get("question_number") or "1")
    tax = question_dict.get("taxonomy") or {}
    subject_name = str(tax.get("subject") or "General")

    ans = question_dict.get("answer") or {}
    corr_labels = {str(x).strip().upper() for x in (ans.get("correct_option_labels") or [])}

    q_model = Question(
        question_id=q_uuid,
        subject_id=uuid.uuid4(),
        question_type=q_type,
        language_code=str(question_dict.get("language") or "en"),
        stem_markdown=stem,
        has_latex=bool(content.get("has_latex", False)),
        format_data=dict(question_dict.get("format_data") or {}),
        answer_payload=dict(ans),
        validation_issues=(
            [
                {
                    "critic_verification": {
                        "reasoning_summary": critic_result.reasoning_summary,
                    }
                }
            ]
            if critic_result
            else []
        ),
        content_hash=_compute_content_hash(stem, raw_opts),
    )

    opts = [
        QuestionOption(
            question_id=q_uuid,
            option_label=str(o.get("label") or idx),
            option_text=str(o.get("text") or ""),
            is_correct=(str(o.get("label") or "").strip().upper() in corr_labels),
            display_order=idx,
        )
        for idx, o in enumerate(raw_opts, start=1)
    ]

    exp_dict = question_dict.get("explanation") or {}
    exps = []
    if exp_dict.get("solution_markdown"):
        exps.append(
            QuestionExplanation(
                question_id=q_uuid,
                solution_markdown=str(exp_dict["solution_markdown"]),
                provenance=str(exp_dict.get("provenance") or "official"),
            )
        )

    proposal = tax_service._classify_single_question(
        q_model=q_model,
        subject_name=subject_name,
        q_num=q_num,
        options=opts,
        explanations=exps,
    )

    # Update taxonomy strictly per Question.schema.json without fabricating uncertain labels
    if proposal.status == "proposed" and proposal.proposed_chapter:
        question_dict["taxonomy"] = {
            "subject": subject_name,
            "chapter": proposal.proposed_chapter,
            "micro_concepts": proposal.proposed_micro_concepts or ["unclassified"],
        }
    else:
        question_dict["taxonomy"] = {
            "subject": subject_name,
            "chapter": None,
            "micro_concepts": ["unclassified"],
        }
        val = question_dict.setdefault("validation", {"status": "unverified", "issues": []})
        issues = val.setdefault("issues", [])
        msg = f"Taxonomy uncertain: {proposal.reasoning}"
        if msg not in issues:
            issues.append(msg)

    return proposal


def _sync_validation_with_critic(
    q_dict: dict[str, Any], critic_res: CriticVerificationResult
) -> None:
    """Synchronize question validation status conservatively with CriticSolverAgent output."""
    val = q_dict.setdefault("validation", {"status": "unverified", "issues": []})
    issues = list(val.get("issues") or [])
    for iss in critic_res.identified_issues:
        if iss not in issues:
            issues.append(iss)
    val["issues"] = issues

    # Strictly keep incomplete / mismatched / ambiguous questions as unverified
    if critic_res.verification_status == "verified" and not critic_res.requires_human_review:
        val["status"] = "verified"
    else:
        val["status"] = "unverified"

    if critic_res.confidence_score is not None:
        val["confidence_score"] = critic_res.confidence_score


_MCQ_QUESTION_TYPES = {
    "mcq_single",
    "mcq_multiple",
    "assertion_reason",
    "match_following",
    "multi_statement",
}


def compute_validation_report(
    paper_key: str,
    bundle: DataExtractionResult,
    mapped: Any,
    adapter: Any,
    run_dir: Path,
    chunks_completed: int,
    total_chunks: int,
    budget_halted: bool,
) -> dict[str, Any]:
    """Compute exact Step 3 validation metrics directly from recovered bundle & adapter telemetry."""
    schema_rejected_qs = [r for r in bundle.rejected_items if r.item_kind == "question"]
    schema_valid = list(bundle.questions)
    critic_by_qid = {v.question_id: v for v in bundle.critic_verifications}

    complete_stems = 0
    complete_options_mcq = 0
    mcq_total = 0
    numerical_total = 0
    with_correct_answer = 0
    with_explanation = 0
    critic_verified = 0
    taxonomy_classified = 0
    incomplete_valid_qs = 0

    for q in schema_valid:
        qid = str(q.get("question_id") or "")
        stem = str((q.get("content") or {}).get("stem") or "").strip()
        if stem:
            complete_stems += 1

        qtype = str(q.get("question_type") or "")
        opts = list(q.get("options") or [])
        if qtype in _MCQ_QUESTION_TYPES:
            mcq_total += 1
            if len(opts) >= 2 and all(str(o.get("text") or "").strip() for o in opts):
                complete_options_mcq += 1
        elif qtype == "numerical":
            numerical_total += 1

        ans = q.get("answer") or {}
        num_ans = ans.get("numerical") or {}
        has_ans = bool(ans.get("correct_option_labels")) or any(
            num_ans.get(k) is not None for k in ("exact_value", "min_value", "max_value")
        )
        if has_ans:
            with_correct_answer += 1

        exp = q.get("explanation") or {}
        if str(exp.get("solution_markdown") or "").strip():
            with_explanation += 1

        c_res = critic_by_qid.get(qid)
        val = q.get("validation") or {}
        is_verified = (
            val.get("status") == "verified"
            and c_res is not None
            and c_res.verification_status == "verified"
            and not c_res.requires_human_review
        )
        if is_verified:
            critic_verified += 1

        if (q.get("taxonomy") or {}).get("chapter") is not None:
            taxonomy_classified += 1

        c_status = c_res.verification_status if c_res else "unavailable"
        if (
            not has_ans
            or c_status in {"incomplete", "answer_mismatch", "ambiguous", "error"}
            or (val.get("issues") and any("missing" in str(i).lower() or "incomplete" in str(i).lower() for i in val["issues"]))
        ):
            incomplete_valid_qs += 1

    critic_status_counts = dict(Counter(v.verification_status for v in bundle.critic_verifications))
    req_log = list(getattr(adapter, "request_log", []) or [])
    req_used = int(getattr(adapter, "requests_used", len(req_log)))
    req_budget = getattr(adapter, "max_gemini_requests", None)

    return {
        "paper_key": paper_key,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "run_dir": str(run_dir),
        "chunks_completed": chunks_completed,
        "total_chunks": total_chunks,
        "budget_halted": budget_halted,
        "bundle_status": bundle.status,
        "metrics": {
            "total_questions_extracted": len(schema_valid) + len(schema_rejected_qs),
            "schema_valid_questions": len(schema_valid),
            "schema_rejected_questions": len(schema_rejected_qs),
            "complete_stems": complete_stems,
            "mcq_questions": mcq_total,
            "numerical_questions": numerical_total,
            "complete_options_mcq": complete_options_mcq,
            "with_correct_answer": with_correct_answer,
            "with_explanation": with_explanation,
            "critic_verified_questions": critic_verified,
            "critic_unverified_or_deferred": len(schema_valid) - critic_verified,
            "critic_status_breakdown": critic_status_counts,
            "taxonomy_classified_questions": taxonomy_classified,
            "taxonomy_unclassified_questions": len(schema_valid) - taxonomy_classified,
            "rejected_or_incomplete_questions": len(schema_rejected_qs) + incomplete_valid_qs,
            "mapper_compatible_questions": len(mapped.questions),
            "mapper_warnings": list(mapped.mapping_warnings),
        },
        "gemini_usage": {
            "requests_consumed": req_used,
            "request_budget": req_budget,
            "configured_model": getattr(adapter, "primary_model", None),
            "candidate_models": list(getattr(adapter, "candidate_models", [])),
            "requests": req_log,
        },
        "rejected_item_details": [
            {
                "question_number": r.question_number,
                "errors": r.errors,
            }
            for r in bundle.rejected_items
        ],
    }


class HistoricalRecoveryPipeline:
    """Orchestrates chunked, resumable recovery from cached Stage 1 `*_dispatched.json` files."""

    def __init__(
        self,
        genai_client: Any | None = None,
        pages_per_chunk: int = 8,
        output_dir: Path = FULL_BUNDLES_DIR,
        chunks_dir: Path = CHUNKS_DIR,
        dispatch_dir: Path = DISPATCH_CACHE_DIR,
        validator: SEPPSchemaValidator | None = None,
        critic_max_retries: int | None = None,
    ) -> None:
        settings = get_settings()
        self.settings = settings
        self.pages_per_chunk = pages_per_chunk
        self.output_dir = output_dir
        self.chunks_dir = chunks_dir
        self.dispatch_dir = dispatch_dir
        self.validator = validator or get_schema_validator()
        self.metadata_extractor = DeterministicMetadataExtractor()
        self.mapper = ExtractionDatabaseMapper()

        raw_key = (settings.gemini_api_key or "").strip()
        if genai_client is not None:
            self.adapter: Any = genai_client
        else:
            self.adapter = SettingsDrivenGeminiAdapter(api_key=raw_key)

        budget = getattr(self.adapter, "max_gemini_requests", None)
        eff_critic_retries = (
            critic_max_retries
            if critic_max_retries is not None
            else (0 if budget is not None and budget <= 5 else 1)
        )

        self.transformer = QuestionTransformationAgent(
            api_key=raw_key or "injected",
            model_name=settings.gemini_model,
            genai_client=self.adapter,
            validator=self.validator,
        )
        self.critic = CriticSolverAgent(
            api_key=raw_key or "injected",
            model_name=settings.gemini_model,
            genai_client=self.adapter,
            max_retries=eff_critic_retries,
        )
        self.taxonomy_service = TaxonomyEnrichmentService(
            min_confidence=0.75,
            api_key=raw_key or "injected",
            model_name=settings.gemini_model,
            genai_client=self.adapter,
            enable_gemini_fallback=True,
        )

    def _remaining_budget(self) -> int | None:
        rem_fn = getattr(self.adapter, "remaining_requests", None)
        return rem_fn() if callable(rem_fn) else None

    def recover_paper(
        self,
        spec: dict[str, Any],
        dispatched_override: DispatchedResourceResult | None = None,
        raw_sha256_override: str | None = None,
        run_critic: bool = True,
        max_chunks: int | None = None,
    ) -> tuple[DataExtractionResult, dict[str, Any]]:
        """Recover a full, schema-validated, Critic-checked, taxonomy-enriched DataExtractionResult."""
        paper_key = spec["paper_key"]
        final_bundle_path = self.output_dir / f"{paper_key}_full_bundle.json"
        if final_bundle_path.exists():
            cached_dict = json.loads(final_bundle_path.read_text(encoding="utf-8"))
            bundle = DataExtractionResult.model_validate(cached_dict)
            return bundle, self._build_paper_summary(paper_key, bundle, resumed=True)

        if dispatched_override is not None:
            dispatched = dispatched_override
        else:
            disp_path = self.dispatch_dir / f"{paper_key}_dispatched.json"
            if not disp_path.exists():
                raise FileNotFoundError(f"Cached Stage 1 dispatched file missing: {disp_path}")
            dispatched = DispatchedResourceResult.model_validate_json(
                disp_path.read_text(encoding="utf-8")
            )

        sha = raw_sha256_override or dispatched.content_sha256
        if not sha or len(sha) != 64:
            pdf_file = BACKEND_DIR / spec["local_path"]
            sha = (
                hashlib.sha256(pdf_file.read_bytes()).hexdigest()
                if pdf_file.exists()
                else hashlib.sha256(paper_key.encode("utf-8")).hexdigest()
            )

        s3_bucket = self.settings.s3_bucket_name or "exam-prep-datalake-c259b675"
        filename = Path(spec["local_path"]).name
        shift_slug = f"{spec['exam_date']}_{spec['shift']}"
        s3_key = f"raw/college_entrance/jee-main/{spec['year']}/{shift_slug}/{filename}"
        raw_file_id = str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:raw:{s3_bucket}:{s3_key}:{sha}")
        )

        caller_meta = TransformationMetadataInput(
            raw_file_id=raw_file_id,
            s3_bucket=s3_bucket,
            s3_key=s3_key,
            raw_sha256=sha,
            exam_category="college_entrance",
            exam_name="jee-main",
            exam_stage="paper-1",
            year=spec["year"],
            shift=shift_slug,
            subject=spec["subject"],
            language="en",
        )
        meta_res: MetadataExtractionResult = self.metadata_extractor.extract(
            dispatched, caller_metadata=caller_meta
        )

        all_chunks = build_page_chunks(dispatched, pages_per_chunk=self.pages_per_chunk)
        chunks_to_run = all_chunks[:max_chunks] if max_chunks is not None else all_chunks
        paper_chunk_dir = self.chunks_dir / paper_key
        paper_chunk_dir.mkdir(parents=True, exist_ok=True)

        chunk_results: list[TransformationResult] = []
        budget_halted = False
        chunks_completed = 0
        for idx, (p_start, p_end, chunk_text) in enumerate(chunks_to_run, start=1):
            c_file = paper_chunk_dir / f"chunk_{idx:02d}_P{p_start}_{p_end}.json"
            if c_file.exists():
                tr = TransformationResult.model_validate_json(c_file.read_text(encoding="utf-8"))
                chunk_results.append(tr)
                chunks_completed += 1
                continue

            if self._remaining_budget() == 0:
                budget_halted = True
                chunk_results.append(
                    TransformationResult(
                        original_source=dispatched.original_source,
                        agent_used=False,
                        agent_available=True,
                        status="error",
                        errors=[
                            f"GeminiBudgetExceededError: Stopped before chunk {idx} (P{p_start}-P{p_end}); request budget reached."
                        ],
                    )
                )
                break

            chunk_ext = dispatched.model_copy(update={"extracted_text": chunk_text})
            tr = self.transformer.transform(
                extraction=chunk_ext,
                metadata=meta_res.transformation_input,
            )
            if tr.status != "error":
                c_file.write_text(tr.model_dump_json(indent=2), encoding="utf-8")
                chunks_completed += 1
            elif any("GeminiBudgetExceededError" in e for e in tr.errors):
                budget_halted = True
            chunk_results.append(tr)
            if budget_halted:
                break

        if max_chunks is not None and len(all_chunks) > max_chunks:
            budget_halted = True

        # Merge chunks & deduplicate overlapping boundary question numbers
        by_qnum: dict[str, dict[str, Any]] = {}
        ordered_qs: list[dict[str, Any]] = []
        merged_contexts: list[dict[str, Any]] = []
        merged_rejected: list[ValidationFailureRecord] = []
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
                    if len(q.get("options") or []) > len(by_qnum[qno].get("options") or []):
                        by_qnum[qno] = q
                else:
                    if qno:
                        by_qnum[qno] = q
                    ordered_qs.append(q)

        seen_qids: set[str] = set()
        merged_questions: list[dict[str, Any]] = []
        for q in ordered_qs:
            ec = q.get("exam_context") or {}
            qno = str(ec.get("question_number") or "").strip()
            chosen = by_qnum.get(qno, q) if qno else q
            if chosen["question_id"] not in seen_qids:
                seen_qids.add(chosen["question_id"])
                merged_questions.append(chosen)

        # Normalize exam metadata & default JEE Main marking rules without inventing missing answers
        for q in merged_questions:
            ec = q.setdefault("exam_context", {})
            ec["exam_category"] = "college_entrance"
            ec["exam_name"] = "jee-main"
            ec["exam_stage"] = "paper-1"
            ec["year"] = spec["year"]
            ec["shift"] = shift_slug
            tax = q.setdefault("taxonomy", {})
            tax["subject"] = spec["subject"]
            tax.setdefault("micro_concepts", ["unclassified"])

            ms = q.setdefault("metadata", {}).setdefault("marking_scheme", {})
            if "positive_marks" not in ms or ms["positive_marks"] is None:
                ms["positive_marks"] = 4
            if "negative_marks" not in ms or ms["negative_marks"] is None:
                ms["negative_marks"] = 0 if q.get("question_type") == "numerical" else 1

        # Enforce initial unverified status until Critic explicitly confirms each question
        for q in merged_questions:
            q.setdefault("validation", {"status": "unverified", "issues": []})["status"] = "unverified"

        # Pass 1: Critic verification (stops cleanly at Gemini request budget; never marks unchecked verified)
        ctx_lookup = {c["context_id"]: c for c in merged_contexts if "context_id" in c}
        critic_verifications: list[CriticVerificationResult] = []
        critic_by_qid: dict[str, CriticVerificationResult] = {}

        if run_critic:
            for q in merged_questions:
                qid = str(q.get("question_id") or "")
                ans = q.get("answer") or {}
                extracted_ans = (
                    ",".join(str(x) for x in ans["correct_option_labels"])
                    if ans.get("correct_option_labels")
                    else None
                )
                if self._remaining_budget() == 0:
                    budget_halted = True
                    c_res = CriticVerificationResult(
                        question_id=qid,
                        extracted_answer=extracted_ans,
                        verification_status="unavailable",
                        reasoning_summary="Deferred: Gemini request budget reached before Critic verification.",
                        identified_issues=["Critic verification deferred: Gemini request budget reached."],
                        requires_human_review=True,
                        attempts=0,
                        agent_available=True,
                    )
                else:
                    c_res = self.critic.verify_question(
                        q, shared_context=ctx_lookup.get(q.get("context_id"))
                    )
                    if c_res.verification_status == "error" and any(
                        "GeminiBudgetExceededError" in iss for iss in c_res.identified_issues
                    ):
                        budget_halted = True
                        c_res = CriticVerificationResult(
                            question_id=qid,
                            extracted_answer=c_res.extracted_answer,
                            verification_status="unavailable",
                            reasoning_summary="Deferred: Gemini request budget reached during Critic verification.",
                            identified_issues=[
                                "Critic verification deferred: Gemini request budget reached."
                            ],
                            requires_human_review=True,
                            attempts=c_res.attempts,
                            agent_available=True,
                        )
                critic_verifications.append(c_res)
                critic_by_qid[qid] = c_res
                _sync_validation_with_critic(q, c_res)

        # Pass 2: Taxonomy classification + final schema check (deterministic works even when budget=0)
        final_valid_questions: list[dict[str, Any]] = []
        orig_tax_fallback = self.taxonomy_service.enable_gemini_fallback
        try:
            for q in merged_questions:
                qid = str(q.get("question_id") or "")
                c_res = critic_by_qid.get(qid)
                self.taxonomy_service.enable_gemini_fallback = (
                    orig_tax_fallback and (self._remaining_budget() != 0)
                )
                _apply_taxonomy_classification(q, c_res, self.taxonomy_service)

                errs = self.validator.validate_question(q)
                if errs:
                    q_num = str((q.get("exam_context") or {}).get("question_number") or "")
                    merged_rejected.append(
                        ValidationFailureRecord(
                            item_kind="question",
                            item_index=len(merged_rejected),
                            question_number=q_num or None,
                            errors=errs,
                            raw_item=q,
                        )
                    )
                else:
                    final_valid_questions.append(q)
        finally:
            self.taxonomy_service.enable_gemini_fallback = orig_tax_fallback

        has_chunk_error = any(tr.status == "error" for tr in chunk_results)
        overall_status: str
        if not final_valid_questions and merged_errors:
            overall_status = "error"
        elif not final_valid_questions and not merged_rejected:
            overall_status = "empty"
        elif merged_rejected or merged_errors or has_chunk_error or budget_halted:
            overall_status = "partial"
        else:
            overall_status = "success"

        merged_tr = TransformationResult(
            original_source=dispatched.original_source,
            agent_used=True,
            agent_available=True,
            shared_contexts=merged_contexts,
            questions=final_valid_questions,
            answer_keys=[],
            rejected_items=merged_rejected,
            uncertainty_flags=list(dict.fromkeys(merged_flags)),
            status=overall_status,  # type: ignore[arg-type]
            warnings=list(dict.fromkeys(merged_warnings)),
            errors=list(dict.fromkeys(merged_errors)),
        )

        bundle = DataExtractionResult(
            original_source=dispatched.original_source,
            route_taken=dispatched.route_taken,
            metadata_result=meta_res,
            transformation_result=merged_tr,
            questions=final_valid_questions,
            shared_contexts=merged_contexts,
            answer_keys=[],
            critic_verifications=critic_verifications,
            rejected_items=merged_rejected,
            uncertainty_flags=merged_tr.uncertainty_flags,
            extraction_mode="gemini_transformer",
            status=overall_status,  # type: ignore[arg-type]
            warnings=merged_tr.warnings,
            errors=merged_tr.errors,
        )

        # Compatibility assertion against ExtractionDatabaseMapper (in-memory only; ZERO DB writes)
        mapped = self.mapper.map_result(bundle)
        if len(mapped.questions) != len(final_valid_questions):
            bundle.warnings.append(
                f"ExtractionDatabaseMapper filtered {len(final_valid_questions) - len(mapped.questions)} item(s)."
            )

        fully_completed = not has_chunk_error and not budget_halted
        self.output_dir.mkdir(parents=True, exist_ok=True)
        saved_bundle_path = (
            final_bundle_path
            if fully_completed
            else (self.output_dir / f"{paper_key}_controlled_bundle.json")
        )
        saved_bundle_path.write_text(
            json.dumps(bundle.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        validation_report = compute_validation_report(
            paper_key=paper_key,
            bundle=bundle,
            mapped=mapped,
            adapter=self.adapter,
            run_dir=self.output_dir,
            chunks_completed=chunks_completed,
            total_chunks=len(all_chunks),
            budget_halted=budget_halted,
        )
        (self.output_dir / f"{paper_key}_validation_report.json").write_text(
            json.dumps(validation_report, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        summary = self._build_paper_summary(
            paper_key, bundle, resumed=False, finalized=fully_completed, bundle_path=saved_bundle_path
        )
        summary["budget_halted"] = budget_halted
        summary["gemini_requests_consumed"] = validation_report["gemini_usage"]["requests_consumed"]
        summary["validation_report_path"] = str(self.output_dir / f"{paper_key}_validation_report.json")
        return bundle, summary

    def _build_paper_summary(
        self,
        paper_key: str,
        bundle: DataExtractionResult,
        resumed: bool,
        finalized: bool = True,
        bundle_path: Path | None = None,
    ) -> dict[str, Any]:
        critic_counts = Counter(v.verification_status for v in bundle.critic_verifications)
        classified = sum(
            1
            for q in bundle.questions
            if (q.get("taxonomy") or {}).get("chapter") is not None
        )
        return {
            "paper_key": paper_key,
            "resumed_from_cache": resumed,
            "finalized": finalized,
            "status": bundle.status,
            "valid_questions": len(bundle.questions),
            "rejected_questions": len(bundle.rejected_items),
            "critic_verified": critic_counts.get("verified", 0),
            "critic_incomplete": critic_counts.get("incomplete", 0),
            "critic_answer_mismatch": critic_counts.get("answer_mismatch", 0),
            "critic_requires_human_review": critic_counts.get("requires_human_review", 0),
            "critic_unavailable": critic_counts.get("unavailable", 0),
            "critic_error": critic_counts.get("error", 0),
            "taxonomy_classified": classified,
            "taxonomy_unclassified": len(bundle.questions) - classified,
            "bundle_path": str(bundle_path or (self.output_dir / f"{paper_key}_full_bundle.json")),
        }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare full recoverable DataExtractionResult bundles from cached dispatched JSONs."
    )
    parser.add_argument(
        "--papers",
        nargs="+",
        default=DEFAULT_PILOT_PAPERS,
        help="Paper keys to process (defaults to 3 representative papers).",
    )
    parser.add_argument(
        "--live-gemini",
        action="store_true",
        help="Must be explicitly passed to permit live Gemini API calls (disabled by default for safety).",
    )
    parser.add_argument(
        "--pages-per-chunk",
        type=int,
        default=8,
        help="Pages per transformation chunk (default: 8).",
    )
    parser.add_argument(
        "--run-dir",
        type=str,
        default=None,
        help="Optional run output directory (or 'auto' for unique timestamped folder under phase3_full_bundles/runs).",
    )
    parser.add_argument(
        "--chunks-dir",
        type=str,
        default=None,
        help="Optional chunks checkpoint directory (defaults to <run-dir>/chunks when --run-dir is set).",
    )
    parser.add_argument(
        "--max-gemini-requests",
        type=int,
        default=None,
        help="Hard cap on total outbound Gemini API requests across all stages & retries.",
    )
    parser.add_argument(
        "--max-attempts-per-model",
        type=int,
        default=None,
        help="Maximum attempts per candidate model (defaults to 1 when --max-gemini-requests is set, else 2).",
    )
    parser.add_argument(
        "--max-chunks",
        type=int,
        default=None,
        help="Optional cap on number of page chunks to process per paper.",
    )
    args = parser.parse_args()

    if not args.live_gemini:
        print(
            "SAFE DRY-CHECK MODE (--live-gemini not passed): verifying cached dispatched inputs "
            "and configuration without invoking Gemini or writing to Supabase."
        )
        settings = get_settings()
        print(f"Configured Gemini model: {settings.gemini_model} | fallbacks: {settings.gemini_fallback_models}")
        for pk in args.papers:
            spec = PAPER_SPECS.get(pk)
            if not spec:
                print(f"  ERROR: Unknown paper_key '{pk}'")
                return 1
            disp = DISPATCH_CACHE_DIR / f"{pk}_dispatched.json"
            print(f"  {pk:18s}: dispatched_exists={disp.exists()}, path={disp.name}")
        return 0

    if args.run_dir == "auto":
        tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        label = "_".join(args.papers)[:32]
        out_dir = FULL_BUNDLES_DIR / "runs" / f"run_{tag}_{label}"
    elif args.run_dir:
        out_dir = Path(args.run_dir)
    else:
        out_dir = FULL_BUNDLES_DIR

    eff_chunks_dir = Path(args.chunks_dir) if args.chunks_dir else (
        out_dir / "chunks" if args.run_dir else CHUNKS_DIR
    )
    eff_attempts = (
        args.max_attempts_per_model
        if args.max_attempts_per_model is not None
        else (1 if args.max_gemini_requests is not None else 2)
    )
    adapter = SettingsDrivenGeminiAdapter(
        max_gemini_requests=args.max_gemini_requests,
        attempts_per_model=eff_attempts,
    )
    pipeline = HistoricalRecoveryPipeline(
        genai_client=adapter,
        pages_per_chunk=args.pages_per_chunk,
        output_dir=out_dir,
        chunks_dir=eff_chunks_dir,
    )
    summaries = []
    for pk in args.papers:
        if pk not in PAPER_SPECS:
            print(f"Skipping unknown paper_key: {pk}")
            continue
        _, summary = pipeline.recover_paper(PAPER_SPECS[pk], max_chunks=args.max_chunks)
        summaries.append(summary)
        print(json.dumps(summary, indent=2))

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "run_dir": str(out_dir),
        "chunks_dir": str(eff_chunks_dir),
        "gemini_requests_consumed": adapter.requests_used,
        "gemini_request_budget": adapter.max_gemini_requests,
        "papers": summaries,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_file = out_dir / "full_recovery_summary.json"
    summary_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
