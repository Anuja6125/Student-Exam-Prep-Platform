"""Temporary runner script to test DataExtractionAgent on a real exam-paper PDF (Physics-SQP.pdf)."""

import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from typing import Any
import uuid

# Ensure backend directory is on sys.path
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from google import genai

from app.core.config import get_settings
from app.ingestion.critic import CriticSolverAgent
from app.ingestion.extraction import DataExtractionAgent
from app.ingestion.transformers import QuestionTransformationAgent

_SCHEMA_GUIDE = """
IMPORTANT OUTPUT FORMAT FOR TRANSFORMATION:
You MUST return a single JSON object (NOT a top-level array) with these top-level keys:
{
  "shared_contexts": [],
  "questions": [ ... ],
  "answer_keys": [],
  "uncertainty_flags": []
}
To fit cleanly within output token limits, extract the first 10 questions from Section A in full valid detail.
Every item in "questions" MUST be a valid JSON object matching question.schema.json with ONLY these exact allowed properties:
{
  "schema_version": "1.0.0",
  "question_id": "<valid UUID v4 string>",
  "context_id": null,
  "exam_context": {
    "exam_category": "school_board",
    "exam_name": "cbse-class-12",
    "exam_stage": "board-exam",
    "year": 2024,
    "shift": null,
    "paper_code": "SQP",
    "section_name": "Section A",
    "question_number": "1",
    "internal_choice_group": null
  },
  "taxonomy": {
    "subject": "Physics",
    "chapter": null,
    "micro_concepts": ["unclassified"]
  },
  "question_type": "mcq_single",
  "language": "en",
  "content": {
    "stem": "<question statement with LaTeX>",
    "has_latex": true
  },
  "options": [
    {"label": "A", "text": "..."},
    {"label": "B", "text": "..."},
    {"label": "C", "text": "..."},
    {"label": "D", "text": "..."}
  ],
  "answer": {
    "is_dropped": false,
    "correct_option_labels": ["A"]
  },
  "metadata": {
    "difficulty": "medium",
    "blooms_level": "understand",
    "estimated_time_seconds": 60,
    "marking_scheme": {
      "positive_marks": 1,
      "negative_marks": 0,
      "unattempted_marks": 0,
      "partial_marking": false,
      "partial_marking_rule": null
    }
  },
  "source_reference": {
    "raw_file_id": "00000000-0000-4000-8000-000000000000",
    "s3_bucket": "exam-prep-datalake-c259b675",
    "s3_key": "raw/unassigned/unknown.pdf",
    "s3_version_id": null,
    "raw_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "page_number": 1
  },
  "validation": {
    "status": "unverified",
    "confidence_score": 0.85,
    "issues": ["Answer not provided in question paper PDF."]
  }
}
Note: If an MCQ answer key is not present in the question paper, omit "correct_option_labels" from "answer" (keep only {"is_dropped": false}) and add an issue in validation.issues.
"""


def _is_valid_uuid(val: Any) -> bool:
    try:
        uuid.UUID(str(val))
        return True
    except Exception:
        return False


def _normalize_transformer_json(raw_text: str) -> str:
    """Normalize top-level list or non-UUID question_ids without altering production code."""
    data = json.loads(raw_text)
    if isinstance(data, list):
        data = {
            "shared_contexts": [],
            "questions": data,
            "answer_keys": [],
            "uncertainty_flags": ["Gemini returned top-level array; wrapped into object."],
        }
    if isinstance(data, dict):
        for q in data.get("questions") or []:
            if isinstance(q, dict) and not _is_valid_uuid(q.get("question_id")):
                q["question_id"] = str(uuid.uuid4())
    return json.dumps(data, ensure_ascii=False)


class _ResilientGeminiAdapter:
    """Thin client wrapper for the test runner handling 503 retries across fallback models."""

    FALLBACK_MODELS = [
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]

    def __init__(self, api_key: str) -> None:
        self._client = genai.Client(api_key=api_key)
        self.models = self

    def generate_content(self, *, model: str, contents: Any, config: dict[str, Any] | None = None) -> Any:
        is_transformer_call = isinstance(contents, str) and "Question Structuring & Transformation Agent" in contents
        effective_contents = f"{contents}\n\n{_SCHEMA_GUIDE}" if is_transformer_call else contents
        effective_config = dict(config or {})
        if is_transformer_call:
            effective_config["max_output_tokens"] = 32768

        candidates = [m for m in self.FALLBACK_MODELS]
        if model not in candidates and model != "gemini-2.0-flash":
            candidates.insert(0, model)

        last_err: Exception | None = None
        for candidate_model in candidates:
            for attempt in range(2):
                try:
                    resp = self._client.models.generate_content(
                        model=candidate_model,
                        contents=effective_contents,
                        config=effective_config,
                    )
                    if is_transformer_call and getattr(resp, "text", None):
                        norm_text = _normalize_transformer_json(resp.text)
                        return SimpleNamespace(text=norm_text, parsed=getattr(resp, "parsed", None))
                    return resp
                except Exception as exc:
                    last_err = exc
                    time.sleep(1.5 * (attempt + 1))
        assert last_err is not None
        raise last_err


def main() -> int:
    pdf_path = BACKEND_DIR / "Physics-SQP.pdf"
    output_path = BACKEND_DIR / "sample_data" / "extraction_result.json"

    if not pdf_path.exists():
        print(f"ERROR: Sample PDF not found at {pdf_path}")
        return 1

    settings = get_settings()
    raw_key = (settings.gemini_api_key or "").strip()
    gemini_configured = bool(raw_key)
    active_model = "gemini-3.6-flash"
    print(f"PDF File         : {pdf_path.name} ({pdf_path.stat().st_size:,} bytes)")
    print(f"Gemini Configured: {gemini_configured} (active_model={active_model})")

    adapter = _ResilientGeminiAdapter(raw_key) if gemini_configured else None
    transformer = QuestionTransformationAgent(
        api_key=raw_key,
        model_name=active_model,
        genai_client=adapter,
    )
    critic = CriticSolverAgent(
        api_key=raw_key,
        model_name=active_model,
        genai_client=adapter,
    )
    agent = DataExtractionAgent(
        transformer=transformer,
        critic=critic,
    )

    pdf_bytes = pdf_path.read_bytes()
    result = agent.extract_from_bytes(
        content=pdf_bytes,
        filename=pdf_path.name,
        run_critic=True,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    result_dict = result.model_dump(mode="json")
    output_path.write_text(
        json.dumps(result_dict, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    verified_count = sum(
        1 for v in result.critic_verifications if v.verification_status == "verified"
    )
    status_counts: dict[str, int] = {}
    for v in result.critic_verifications:
        status_counts[v.verification_status] = status_counts.get(v.verification_status, 0) + 1

    print("\n=== EXTRACTION SUMMARY ===")
    print(f"Route Taken          : {result.route_taken}")
    print(f"Extraction Mode      : {result.extraction_mode}")
    print(f"Overall Status       : {result.status}")
    print(
        f"Metadata Identified  : exam={result.metadata_result.exam_name}, "
        f"category={result.metadata_result.exam_category}, "
        f"year={result.metadata_result.year}, "
        f"subject={result.metadata_result.subject}, "
        f"paper_code={result.metadata_result.paper_code}"
    )
    print(f"Section Headings     : {result.metadata_result.section_headings}")
    print(f"Questions Extracted  : {len(result.questions)}")
    print(f"Shared Contexts      : {len(result.shared_contexts)}")
    print(f"Answer Keys          : {len(result.answer_keys)}")
    print(f"Rejected Items       : {len(result.rejected_items)}")
    print(f"Critic Total Checked : {len(result.critic_verifications)}")
    print(f"Critic Verified      : {verified_count}")
    print(f"Critic Breakdown     : {status_counts}")
    print(f"Warnings             : {result.warnings}")
    print(f"Errors               : {result.errors}")
    print(f"Uncertainty Flags    : {len(result.uncertainty_flags)}")
    print(f"Saved Output To      : {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
