"""Offline tests for HistoricalRecoveryPipeline (`recover_full_and_load.py`).

Verifies configuration-driven model selection, JSON normalization, schema validation,
Critic verification sync, Taxonomy enrichment, chunked resumability, and
`ExtractionDatabaseMapper` compatibility with ZERO live Gemini or Supabase calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest

from app.core.config import get_settings
from app.ingestion.critic.schemas import IndependentSolveOutput
from app.ingestion.dispatcher.schemas import DispatchedResourceResult
from app.ingestion.extraction.schemas import DataExtractionResult
from app.ingestion.transformers import get_schema_validator
from app.services.exam_data_service import ExtractionDatabaseMapper
from app.services.taxonomy_enrichment_service import (
    GeminiTaxonomyOutput,
    TaxonomyEnrichmentService,
)
from scripts.recover_full_and_load import (
    PAPER_SPECS,
    HistoricalRecoveryPipeline,
    SettingsDrivenGeminiAdapter,
    build_page_chunks,
)

RAW_SHA = "b" * 64


class _OfflineMockGeminiClient:
    """Routes Transformation, Critic, and Taxonomy calls offline deterministically."""

    def __init__(self, fail_chunk2_attempts: int = 0) -> None:
        self.models = self
        self.tx_calls = 0
        self.critic_calls = 0
        self.tax_calls = 0
        self.models_seen: list[str] = []
        self._remaining_chunk2_failures = fail_chunk2_attempts

    def generate_content(self, *, model: str, contents: str, config: dict | None = None):
        self.models_seen.append(model)

        if "Question Structuring & Transformation Agent" in contents:
            self.tx_calls += 1
            if "[PAGE 9]" in contents and self._remaining_chunk2_failures > 0:
                self._remaining_chunk2_failures -= 1
                raise RuntimeError("503 UNAVAILABLE simulated chunk outage")

            if "[PAGE 1]" in contents:
                # Emit top-level array + empty solution_markdown + invalid Q2 to test normalization
                payload = [
                    {
                        "schema_version": "1.0.0",
                        "question_id": "not-a-uuid",
                        "context_id": None,
                        "exam_context": {
                            "exam_category": "college_entrance",
                            "exam_name": "jee-main",
                            "exam_stage": "paper-1",
                            "year": 2024,
                            "shift": "2024-02-01_shift-1",
                            "paper_code": None,
                            "section_name": "Section A",
                            "question_number": "1",
                            "internal_choice_group": None,
                        },
                        "taxonomy": {
                            "subject": "Chemistry",
                            "chapter": None,
                            "micro_concepts": ["unclassified"],
                        },
                        "question_type": "mcq_single",
                        "language": "en",
                        "content": {
                            "stem": "Compound X (C6H7N) forms product Y on treatment with reagent R. Identify Y:",
                            "has_latex": False,
                        },
                        "options": [
                            {"label": "A", "text": "CATTAGCT"},
                            {"label": "B", "text": "TACGAAGT"},
                            {"label": "C", "text": "GTACTTAC"},
                            {"label": "D", "text": "ATGCGACT"},
                        ],
                        "answer": {"is_dropped": False, "correct_option_labels": ["B"]},
                        "explanation": {"solution_markdown": "   ", "provenance": "subject_expert"},
                        "metadata": {
                            "difficulty": "easy",
                            "blooms_level": "understand",
                            "marking_scheme": {"positive_marks": 4, "negative_marks": 1},
                        },
                        "source_reference": {
                            "raw_file_id": str(uuid.uuid4()),
                            "s3_bucket": "b",
                            "s3_key": "k",
                            "raw_sha256": RAW_SHA,
                            "page_number": 1,
                        },
                        "validation": {"status": "unverified", "confidence_score": 0.9, "issues": []},
                    },
                    # Intentionally incomplete MCQ with 1 option -> must be rejected by SEPPSchemaValidator
                    {
                        "schema_version": "1.0.0",
                        "question_id": str(uuid.uuid4()),
                        "context_id": None,
                        "exam_context": {
                            "exam_category": "college_entrance",
                            "exam_name": "jee-main",
                            "exam_stage": "paper-1",
                            "year": 2024,
                            "shift": "2024-02-01_shift-1",
                            "paper_code": None,
                            "section_name": "Section A",
                            "question_number": "2",
                            "internal_choice_group": None,
                        },
                        "taxonomy": {
                            "subject": "Chemistry",
                            "chapter": None,
                            "micro_concepts": ["unclassified"],
                        },
                        "question_type": "mcq_single",
                        "language": "en",
                        "content": {"stem": "Missing options diagram question", "has_latex": False},
                        "options": [{"label": "A", "text": "Only one"}],
                        "answer": {"is_dropped": False, "correct_option_labels": []},
                        "metadata": {
                            "difficulty": "medium",
                            "blooms_level": "apply",
                            "marking_scheme": {"positive_marks": 4, "negative_marks": 1},
                        },
                        "source_reference": {
                            "raw_file_id": str(uuid.uuid4()),
                            "s3_bucket": "b",
                            "s3_key": "k",
                            "raw_sha256": RAW_SHA,
                            "page_number": 2,
                        },
                        "validation": {"status": "unverified", "confidence_score": 0.5, "issues": []},
                    },
                ]
                return SimpleNamespace(text=json.dumps(payload))

            # Chunk 2 numerical question (complete with solution)
            payload2 = {
                "shared_contexts": [],
                "questions": [
                    {
                        "schema_version": "1.0.0",
                        "question_id": str(uuid.uuid4()),
                        "context_id": None,
                        "exam_context": {
                            "exam_category": "college_entrance",
                            "exam_name": "jee-main",
                            "exam_stage": "paper-1",
                            "year": 2024,
                            "shift": "2024-02-01_shift-1",
                            "paper_code": None,
                            "section_name": "Section B",
                            "question_number": "21",
                            "internal_choice_group": None,
                        },
                        "taxonomy": {
                            "subject": "Chemistry",
                            "chapter": None,
                            "micro_concepts": ["unclassified"],
                        },
                        "question_type": "numerical",
                        "language": "en",
                        "content": {
                            "stem": "Compute 6 * 7 as standard integer check.",
                            "has_latex": False,
                        },
                        "answer": {
                            "is_dropped": False,
                            "numerical": {"exact_value": 42, "min_value": 42, "max_value": 42},
                        },
                        "explanation": {
                            "solution_markdown": "Multiplying 6 by 7 yields 42.",
                            "provenance": "official",
                        },
                        "metadata": {
                            "difficulty": "easy",
                            "blooms_level": "apply",
                            "marking_scheme": {"positive_marks": 4, "negative_marks": 0},
                        },
                        "source_reference": {
                            "raw_file_id": str(uuid.uuid4()),
                            "s3_bucket": "b",
                            "s3_key": "k",
                            "raw_sha256": RAW_SHA,
                            "page_number": 9,
                        },
                        "validation": {"status": "unverified", "confidence_score": 0.9, "issues": []},
                    }
                ],
                "answer_keys": [],
                "uncertainty_flags": [],
            }
            return SimpleNamespace(text=json.dumps(payload2))

        if "Independent Critic/Solver Agent" in contents:
            self.critic_calls += 1
            if '"question_type": "numerical"' in contents:
                return SimpleNamespace(
                    parsed=IndependentSolveOutput(
                        solvable=True,
                        independent_answer="42",
                        independent_numeric_value=42.0,
                        python_check_expression="6 * 7",
                        reasoning_summary="6 * 7 = 42.",
                        confidence_score=0.98,
                    )
                )
            return SimpleNamespace(
                parsed=IndependentSolveOutput(
                    solvable=True,
                    independent_answer="B",
                    reasoning_summary="Base pairing A-T and G-C gives TACGAAGT.",
                    confidence_score=0.97,
                )
            )

        if "Canonical JEE Main Taxonomy Classifier" in contents:
            self.tax_calls += 1
            return SimpleNamespace(
                parsed=GeminiTaxonomyOutput(
                    chapter_name="Organic Compounds Containing Nitrogen",
                    micro_concepts=["Amines and Diazonium Salts"],
                    supporting_signals=[
                        "C6H7N aromatic nitrogen compound",
                        "primary amine reagent reaction",
                    ],
                    reasoning="Primary aromatic amine reaction belongs to Organic Compounds Containing Nitrogen.",
                )
            )

        raise AssertionError(f"Unexpected prompt in mock client: {contents[:120]}")


def _make_fake_dispatched(filename: str) -> DispatchedResourceResult:
    pages = [
        {"page_number": i, "text": f"Sample content for page {i}", "needs_ocr": False}
        for i in range(1, 11)
    ]
    return DispatchedResourceResult(
        source_kind="file",
        original_source=filename,
        content_sha256=RAW_SHA,
        route_taken="docling_pdf",
        detected_file_type="pdf",
        mime_type="application/pdf",
        extracted_text="\n".join(p["text"] for p in pages),
        page_count=10,
        payload={"docling_result": {"pages": pages}},
        status="success",
    )


def test_settings_and_taxonomy_service_use_configured_gemini_model() -> None:
    settings = get_settings()
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    tax_svc = TaxonomyEnrichmentService(enable_gemini_fallback=False)
    assert tax_svc.model_name == settings.gemini_model


def test_offline_recovery_pipeline_schema_critic_taxonomy_and_loader_compatibility(
    tmp_path: Path,
) -> None:
    mock_raw = _OfflineMockGeminiClient()
    adapter = SettingsDrivenGeminiAdapter(api_key="test-key", underlying_client=mock_raw)
    pipeline = HistoricalRecoveryPipeline(
        genai_client=adapter,
        pages_per_chunk=8,
        output_dir=tmp_path / "bundles",
        chunks_dir=tmp_path / "chunks",
        dispatch_dir=tmp_path / "dispatch",
    )

    spec = PAPER_SPECS["2024_chemistry"]
    fake_dispatched = _make_fake_dispatched("2024_chem.pdf")
    chunks = build_page_chunks(fake_dispatched, pages_per_chunk=8)
    assert len(chunks) == 2

    bundle, summary = pipeline.recover_paper(
        spec, dispatched_override=fake_dispatched, raw_sha256_override=RAW_SHA
    )

    # Verify strict validation: Q1 and Q21 valid, malformed Q2 rejected without silent discard
    assert bundle.status == "partial"
    assert len(bundle.questions) == 2
    assert len(bundle.rejected_items) == 1
    assert bundle.rejected_items[0].question_number == "2"

    # Verify JSON Schema validation passes cleanly on all accepted questions
    validator = get_schema_validator()
    for q in bundle.questions:
        assert validator.validate_question(q) == []

    # Verify enrichment: Q1 has canonical Chemistry chapter, Q1 & Q21 are Critic verified
    q1 = bundle.questions[0]
    assert q1["taxonomy"]["chapter"] == "Organic Compounds Containing Nitrogen"
    assert q1["taxonomy"]["micro_concepts"] == ["Amines and Diazonium Salts"]
    assert q1["validation"]["status"] == "verified"
    assert "explanation" not in q1  # blank solution_markdown stripped instead of invented

    q21 = bundle.questions[1]
    assert q21["question_type"] == "numerical"
    assert q21["answer"]["numerical"]["exact_value"] == 42
    assert q21["explanation"]["solution_markdown"] == "Multiplying 6 by 7 yields 42."

    # Verify saved bundle deserializes into DataExtractionResult & maps cleanly for ExtractionDatabaseLoader
    saved_file = tmp_path / "bundles" / "2024_chemistry_full_bundle.json"
    assert saved_file.exists()
    reloaded = DataExtractionResult.model_validate_json(saved_file.read_text(encoding="utf-8"))
    mapped = ExtractionDatabaseMapper().map_result(reloaded)
    assert mapped.exam_code == "jee-main"
    assert mapped.exam_year == 2024
    assert mapped.shift_name == "2024-02-01_shift-1"
    assert len(mapped.questions) == 2
    assert mapped.questions[0].chapter_name == "Organic Compounds Containing Nitrogen"
    assert mapped.questions[0].options[1].is_correct is True
    assert mapped.questions[0].validation_status == "verified"
    assert summary["finalized"] is True
    assert summary["valid_questions"] == 2
    assert summary["rejected_questions"] == 1
    assert summary["critic_verified"] == 2


def test_recovery_pipeline_resumes_completed_chunks_without_reprocessing(tmp_path: Path) -> None:
    # 2 failures exhaust both internal attempts on Chunk 2 in run 1; run 2 succeeds
    mock_raw = _OfflineMockGeminiClient(fail_chunk2_attempts=2)
    adapter = SettingsDrivenGeminiAdapter(
        api_key="test-key",
        primary_model="gemini-3.5-flash-lite",
        fallback_models=[],
        underlying_client=mock_raw,
    )
    pipeline = HistoricalRecoveryPipeline(
        genai_client=adapter,
        pages_per_chunk=8,
        output_dir=tmp_path / "bundles",
        chunks_dir=tmp_path / "chunks",
        dispatch_dir=tmp_path / "dispatch",
    )

    spec = PAPER_SPECS["2024_chemistry"]
    fake_dispatched = _make_fake_dispatched("2024_chem.pdf")

    # First run: chunk 1 succeeds and checkpoints; chunk 2 exhausts retries -> paper NOT finalized
    bundle_partial, summary1 = pipeline.recover_paper(
        spec, dispatched_override=fake_dispatched, raw_sha256_override=RAW_SHA
    )
    chunk1_file = tmp_path / "chunks" / "2024_chemistry" / "chunk_01_P1_8.json"
    chunk2_file = tmp_path / "chunks" / "2024_chemistry" / "chunk_02_P9_10.json"
    final_file = tmp_path / "bundles" / "2024_chemistry_full_bundle.json"
    assert chunk1_file.exists()
    assert not chunk2_file.exists()  # failed chunk was not cached as valid
    assert not final_file.exists()  # paper is not finalized while any chunk errored
    assert summary1["finalized"] is False
    tx_calls_run1 = mock_raw.tx_calls

    # Second run: chunk 1 loaded from checkpoint (zero TX call); only chunk 2 calls Gemini
    bundle_resumed, summary2 = pipeline.recover_paper(
        spec, dispatched_override=fake_dispatched, raw_sha256_override=RAW_SHA
    )
    assert chunk2_file.exists()
    assert final_file.exists()
    assert summary2["finalized"] is True
    assert summary2["resumed_from_cache"] is False
    assert mock_raw.tx_calls == tx_calls_run1 + 1
    assert len(bundle_resumed.questions) == 2

    # Third run: loads finalized full_bundle.json immediately with zero additional Gemini calls
    calls_before_run3 = mock_raw.tx_calls + mock_raw.critic_calls + mock_raw.tax_calls
    bundle_cached, summary3 = pipeline.recover_paper(
        spec, dispatched_override=fake_dispatched, raw_sha256_override=RAW_SHA
    )
    assert summary3["resumed_from_cache"] is True
    assert summary3["finalized"] is True
    assert (mock_raw.tx_calls + mock_raw.critic_calls + mock_raw.tax_calls) == calls_before_run3
    assert len(bundle_cached.questions) == 2


def test_controlled_budget_cap_enforces_max_5_requests_and_unverified_isolation(
    tmp_path: Path,
) -> None:
    """Enforce <= 5 total outbound Gemini calls, keep unchecked questions unverified, and preserve checkpoints."""

    class _MultiQuestionMock:
        def __init__(self) -> None:
            self.models = self
            self.total_calls = 0

        def _make_q(self, qnum: str, page: int, verified_claim: bool = False) -> dict:
            return {
                "schema_version": "1.0.0",
                "question_id": str(uuid.uuid4()),
                "context_id": None,
                "exam_context": {
                    "exam_category": "college_entrance",
                    "exam_name": "jee-main",
                    "exam_stage": "paper-1",
                    "year": 2024,
                    "shift": "2024-02-01_shift-1",
                    "paper_code": None,
                    "section_name": "Section A",
                    "question_number": qnum,
                    "internal_choice_group": None,
                },
                "taxonomy": {
                    "subject": "Chemistry",
                    "chapter": None,
                    "micro_concepts": ["unclassified"],
                },
                "question_type": "mcq_single",
                "language": "en",
                "content": {
                    "stem": (
                        f"Question {qnum}: Nernst equation EMF electrode potential standard cell potential check."
                    ),
                    "has_latex": False,
                },
                "options": [
                    {"label": "A", "text": "Opt 1"},
                    {"label": "B", "text": "Opt 2"},
                    {"label": "C", "text": "Opt 3"},
                    {"label": "D", "text": "Opt 4"},
                ],
                "answer": {"is_dropped": False, "correct_option_labels": ["B"]},
                "explanation": {"solution_markdown": "Standard EMF relation.", "provenance": "official"},
                "metadata": {
                    "difficulty": "medium",
                    "blooms_level": "apply",
                    "marking_scheme": {"positive_marks": 4, "negative_marks": 1},
                },
                "source_reference": {
                    "raw_file_id": str(uuid.uuid4()),
                    "s3_bucket": "b",
                    "s3_key": "k",
                    "raw_sha256": RAW_SHA,
                    "page_number": page,
                },
                # Intentionally emit 'verified' in raw transform to prove pipeline resets it before Critic
                "validation": {
                    "status": "verified" if verified_claim else "unverified",
                    "confidence_score": 0.9,
                    "issues": [],
                },
            }

        def generate_content(self, *, model: str, contents: str, config: dict | None = None):
            self.total_calls += 1
            if "Question Structuring & Transformation Agent" in contents:
                if "[PAGE 1]" in contents:
                    qs = [self._make_q("1", 1), self._make_q("2", 2)]
                elif "[PAGE 9]" in contents:
                    qs = [self._make_q("3", 9, verified_claim=True)]
                else:
                    qs = [self._make_q("4", 17, verified_claim=True)]
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "shared_contexts": [],
                            "questions": qs,
                            "answer_keys": [],
                            "uncertainty_flags": [],
                        }
                    )
                )
            if "Independent Critic/Solver Agent" in contents:
                return SimpleNamespace(
                    parsed=IndependentSolveOutput(
                        solvable=True,
                        independent_answer="B",
                        reasoning_summary="Verified option B.",
                        confidence_score=0.95,
                    )
                )
            raise AssertionError(f"Unexpected Gemini call #{self.total_calls}: {contents[:100]}")

    pages = [{"page_number": i, "text": f"Page {i} text", "needs_ocr": False} for i in range(1, 25)]
    dispatched_24 = DispatchedResourceResult(
        source_kind="file",
        original_source="2024_chem.pdf",
        content_sha256=RAW_SHA,
        route_taken="docling_pdf",
        detected_file_type="pdf",
        mime_type="application/pdf",
        extracted_text="\n".join(p["text"] for p in pages),
        page_count=24,
        payload={"docling_result": {"pages": pages}},
        status="success",
    )

    mock_raw = _MultiQuestionMock()
    adapter = SettingsDrivenGeminiAdapter(
        api_key="test-key",
        max_gemini_requests=5,
        attempts_per_model=1,
        underlying_client=mock_raw,
    )
    run_dir = tmp_path / "run_cap5"
    pipeline = HistoricalRecoveryPipeline(
        genai_client=adapter,
        pages_per_chunk=8,
        output_dir=run_dir,
        chunks_dir=run_dir / "chunks",
        dispatch_dir=tmp_path / "dispatch",
    )
    bundle, summary = pipeline.recover_paper(
        PAPER_SPECS["2024_chemistry"],
        dispatched_override=dispatched_24,
        raw_sha256_override=RAW_SHA,
    )

    # 3 chunks + 2 Critic calls = exact 5 outbound calls; Q3 & Q4 Critic deferred, deterministic taxonomy still ran
    assert adapter.requests_used == 5
    assert mock_raw.total_calls == 5
    assert summary["budget_halted"] is True
    assert summary["gemini_requests_consumed"] == 5
    assert len(bundle.questions) == 4
    assert summary["critic_verified"] == 2
    assert summary["critic_unavailable"] == 2

    # Q3 & Q4 MUST remain unverified even though raw mock claimed "verified" before Critic
    assert bundle.questions[0]["validation"]["status"] == "verified"
    assert bundle.questions[1]["validation"]["status"] == "verified"
    assert bundle.questions[2]["validation"]["status"] == "unverified"
    assert bundle.questions[3]["validation"]["status"] == "unverified"

    # Separate controlled bundle & validation report saved; all 3 chunk checkpoints preserved; full_bundle not marked finalized
    assert (run_dir / "2024_chemistry_controlled_bundle.json").exists()
    assert (run_dir / "2024_chemistry_validation_report.json").exists()
    assert not (run_dir / "2024_chemistry_full_bundle.json").exists()
    assert (run_dir / "chunks" / "2024_chemistry" / "chunk_01_P1_8.json").exists()
    assert (run_dir / "chunks" / "2024_chemistry" / "chunk_02_P9_16.json").exists()
    assert (run_dir / "chunks" / "2024_chemistry" / "chunk_03_P17_24.json").exists()

    mapped = ExtractionDatabaseMapper().map_result(bundle)
    assert len(mapped.questions) == 4
    assert mapped.questions[0].validation_status == "verified"
    assert mapped.questions[2].validation_status == "unverified"
