"""Unit tests for Phase 11 Question Structuring & Transformation Agent (mocked Gemini)."""

import json
from types import SimpleNamespace

from app.ingestion.dispatcher.schemas import DispatchedResourceResult
from app.ingestion.transformers import (
    QuestionTransformationAgent,
    TransformationMetadataInput,
)

RAW_SHA = "a3f9c2e18b4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7"
RAW_FILE_ID = "cccccccc-cccc-4ccc-8ccc-ccccccccc001"


def _make_extraction(text: str, filename: str = "exam_2024.pdf") -> DispatchedResourceResult:
    return DispatchedResourceResult(
        source_kind="file",
        original_source=filename,
        content_sha256=RAW_SHA,
        route_taken="docling_pdf",
        detected_file_type="pdf",
        extracted_text=text,
        page_count=1,
        status="success",
    )


def _make_meta() -> TransformationMetadataInput:
    return TransformationMetadataInput(
        exam_category="college_entrance",
        exam_name="jee-main",
        year=2024,
        shift="jan-27-shift-1",
        subject="Physics",
        raw_file_id=RAW_FILE_ID,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key="raw/college-entrance/jee-main/2024/physics/jan-27-shift-1/a3f9c2e18b4d_paper.pdf",
        raw_sha256=RAW_SHA,
    )


def _base_mcq(q_id: str, q_num: str, stem: str, **overrides) -> dict:
    q = {
        "schema_version": "1.0.0",
        "question_id": q_id,
        "context_id": None,
        "exam_context": {
            "exam_category": "college_entrance",
            "exam_name": "jee-main",
            "year": 2024,
            "question_number": q_num,
        },
        "taxonomy": {"subject": "Physics", "chapter": None, "micro_concepts": ["unclassified"]},
        "question_type": "mcq_single",
        "language": "en",
        "content": {"stem": stem, "has_latex": False},
        "options": [
            {"label": "A", "text": "Option 1"},
            {"label": "B", "text": "Option 2"},
            {"label": "C", "text": "Option 3"},
            {"label": "D", "text": "Option 4"},
        ],
        "answer": {"is_dropped": False, "correct_option_labels": ["A"]},
        "metadata": {
            "difficulty": "medium",
            "blooms_level": "apply",
            "marking_scheme": {"positive_marks": 4, "negative_marks": 1},
        },
        "source_reference": {
            "raw_file_id": RAW_FILE_ID,
            "s3_bucket": "exam-prep-datalake-c259b675",
            "s3_key": "raw/placeholder.pdf",
            "raw_sha256": RAW_SHA,
            "page_number": 1,
        },
        "validation": {"status": "auto_validated", "confidence_score": 0.95, "issues": []},
    }
    q.update(overrides)
    return q


class _FakeGemini:
    def __init__(self, payload: dict | str | Exception) -> None:
        self._payload = payload
        self.models = self

    def generate_content(self, **kwargs):
        if isinstance(self._payload, Exception):
            raise self._payload
        text = self._payload if isinstance(self._payload, str) else json.dumps(self._payload)
        return SimpleNamespace(text=text)


def test_standard_mcq_four_options_and_source_metadata_preserved() -> None:
    bundle = {
        "shared_contexts": [],
        "questions": [_base_mcq("11111111-1111-4111-8111-111111111101", "1", "What is SI unit of force?")],
        "answer_keys": [],
        "uncertainty_flags": [],
    }
    agent = QuestionTransformationAgent(api_key="k", genai_client=_FakeGemini(bundle))
    res = agent.transform(_make_extraction("Q1. What is SI unit of force?"), _make_meta())
    assert res.status == "success"
    assert len(res.questions) == 1
    assert len(res.questions[0]["options"]) == 4
    # Authoritative S3 key from metadata must override any placeholder from LLM
    assert res.questions[0]["source_reference"]["s3_key"].endswith("a3f9c2e18b4d_paper.pdf")


def test_question_without_options_numerical_and_math() -> None:
    num_q = _base_mcq(
        "11111111-1111-4111-8111-111111111102",
        "24",
        "Find $\\int_0^1 x^2\\,dx$ multiplied by 3.",
        question_type="numerical",
        content={"stem": "Find $\\int_0^1 x^2\\,dx$ multiplied by 3.", "has_latex": True},
        answer={"is_dropped": False, "numerical": {"exact_value": 1, "min_value": 1, "max_value": 1}},
    )
    del num_q["options"]
    agent = QuestionTransformationAgent(
        api_key="k", genai_client=_FakeGemini({"questions": [num_q]})
    )
    res = agent.transform(_make_extraction("Q24. Find integral..."), _make_meta())
    assert res.status == "success"
    assert res.questions[0]["question_type"] == "numerical"
    assert res.questions[0]["content"]["has_latex"] is True


def test_multiple_questions_on_one_page_and_diagram_reference() -> None:
    q1 = _base_mcq("11111111-1111-4111-8111-111111111103", "1", "First question on page 1.")
    q2 = _base_mcq(
        "11111111-1111-4111-8111-111111111104",
        "2",
        "Refer to the circuit diagram shown.",
        content={
            "stem": "Refer to the circuit diagram shown.",
            "has_latex": False,
            "assets": [
                {
                    "file_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaa001",
                    "s3_bucket": "exam-prep-datalake-c259b675",
                    "s3_key": "processed/jee/q2-diagram.png",
                    "role": "stem_diagram",
                    "mime_type": "image/png",
                }
            ],
        },
    )
    agent = QuestionTransformationAgent(
        api_key="k", genai_client=_FakeGemini({"questions": [q1, q2]})
    )
    res = agent.transform(_make_extraction("Q1... Q2 Refer to diagram..."), _make_meta())
    assert res.status == "success"
    assert len(res.questions) == 2
    assert len(res.questions[1]["content"]["assets"]) == 1


def test_shared_passage_association() -> None:
    ctx_id = "99999999-9999-4999-8999-999999999901"
    ctx = {
        "schema_version": "1.0.0",
        "context_id": ctx_id,
        "context_type": "reading_passage",
        "language": "en",
        "body_markdown": "Optical fibres rely on Total Internal Reflection.",
        "has_latex": False,
        "source_reference": {
            "raw_file_id": RAW_FILE_ID,
            "s3_bucket": "exam-prep-datalake-c259b675",
            "s3_key": "raw/p.pdf",
            "raw_sha256": RAW_SHA,
        },
    }
    q = _base_mcq("11111111-1111-4111-8111-111111111105", "10", "Based on the passage...", context_id=ctx_id)
    agent = QuestionTransformationAgent(
        api_key="k", genai_client=_FakeGemini({"shared_contexts": [ctx], "questions": [q]})
    )
    res = agent.transform(_make_extraction("Passage... Q10..."), _make_meta())
    assert res.status == "success"
    assert len(res.shared_contexts) == 1
    assert res.questions[0]["context_id"] == ctx_id


def test_ambiguous_question_number_flagged() -> None:
    q = _base_mcq(
        "11111111-1111-4111-8111-111111111106",
        "UNKNOWN-1",
        "Question with missing number.",
        validation={"status": "unverified", "confidence_score": 0.6, "issues": ["Question number missing in scan."]},
    )
    agent = QuestionTransformationAgent(
        api_key="k", genai_client=_FakeGemini({"questions": [q]})
    )
    res = agent.transform(_make_extraction("...Question with missing number."), _make_meta())
    assert res.status == "success"
    assert any("Question number missing" in f for f in res.uncertainty_flags)


def test_answer_key_extraction_and_unmatched_flagging() -> None:
    q = _base_mcq("11111111-1111-4111-8111-111111111107", "1", "Sample Q1")
    ak = {
        "schema_version": "1.0.0",
        "answer_key_id": "eeeeeeee-eeee-4eee-8eee-eeeeeeeee001",
        "exam_name": "jee-main",
        "year": 2024,
        "key_type": "official_final",
        "is_canonical": True,
        "source_reference": {
            "raw_file_id": RAW_FILE_ID,
            "s3_bucket": "exam-prep-datalake-c259b675",
            "s3_key": "raw/key.pdf",
            "raw_sha256": RAW_SHA,
        },
        "entries": [
            {"question_number": "1", "is_dropped": False, "correct_option_labels": ["A"]},
            {"question_number": "99", "is_dropped": False, "correct_option_labels": ["C"]},
        ],
    }
    agent = QuestionTransformationAgent(
        api_key="k", genai_client=_FakeGemini({"questions": [q], "answer_keys": [ak]})
    )
    res = agent.transform(_make_extraction("Q1... Answer Key: 1-A, 99-C"), _make_meta())
    assert res.status == "partial"
    assert len(res.answer_keys) == 1
    assert "99" in res.unmatched_answer_entries


def test_malformed_gemini_output_rejected() -> None:
    agent = QuestionTransformationAgent(api_key="k", genai_client=_FakeGemini("NOT VALID JSON{{{"))
    res = agent.transform(_make_extraction("Q1..."), _make_meta())
    assert res.status == "error"
    assert len(res.errors) > 0


def test_json_schema_validation_failure_quarantines_item() -> None:
    bad_q = _base_mcq("not-a-uuid", "1", "Invalid MCQ missing options")
    del bad_q["options"]  # violates conditional if-then for mcq_single!
    agent = QuestionTransformationAgent(
        api_key="k", genai_client=_FakeGemini({"questions": [bad_q]})
    )
    res = agent.transform(_make_extraction("Q1..."), _make_meta())
    assert res.status == "error"
    assert len(res.questions) == 0
    assert len(res.rejected_items) == 1
    assert any("options" in e for e in res.rejected_items[0].errors)


def test_gemini_unavailable_fallback() -> None:
    agent = QuestionTransformationAgent(api_key="", genai_client=None)
    res = agent.transform(_make_extraction("Q1..."), _make_meta())
    assert res.status == "unavailable"
    assert res.agent_available is False
    assert res.agent_used is False
