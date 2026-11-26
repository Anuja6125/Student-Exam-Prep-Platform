"""Phase 14 tests for deterministic database mapping and transactional loading."""

import json
from pathlib import Path
from typing import Generator

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.session import get_engine
from app.ingestion.critic.schemas import CriticVerificationResult
from app.ingestion.extraction.schemas import (
    DataExtractionResult,
    MetadataExtractionResult,
)
from app.ingestion.transformers.schemas import (
    TransformationMetadataInput,
    TransformationResult,
)
from app.models import (
    EXAM_DATA_SCHEMA,
    STORAGE_SCHEMA,
    ExamPaper,
    Question,
    QuestionOption,
    SharedContext,
)
from app.services.exam_data_service import (
    ExtractionDatabaseLoader,
    ExtractionDatabaseMapper,
)

RAW_SHA = "a3f9c2e18b4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7"
RAW_FILE_ID = "cccccccc-cccc-4ccc-8ccc-ccccccccc001"
CTX_ID = "99999999-9999-4999-8999-999999999901"


@pytest.fixture()
def pg_test_session() -> Generator[Session, None, None]:
    """Provide an isolated PostgreSQL transaction that rolls back all DDL & DML on teardown."""
    engine = get_engine()
    conn = engine.connect()
    outer_tx = conn.begin()
    try:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {STORAGE_SCHEMA}"))
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {EXAM_DATA_SCHEMA}"))
        Base.metadata.create_all(bind=conn)
        session = Session(bind=conn, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
    finally:
        outer_tx.rollback()
        conn.close()


def _sample_extraction_result(
    with_context: bool = False,
    with_answer_key: bool = False,
    critic_status: str = "verified",
) -> DataExtractionResult:
    t_in = TransformationMetadataInput(
        exam_category="school_board",
        exam_name="cbse-class-12",
        exam_stage="board-exam",
        year=2024,
        paper_code="55/1/1",
        subject="Physics",
        raw_file_id=RAW_FILE_ID,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key="raw/school-board/cbse-class-12/2024/physics/sqp.pdf",
        raw_sha256=RAW_SHA,
    )
    meta = MetadataExtractionResult(
        exam_category="school_board",
        exam_name="cbse-class-12",
        exam_stage="board-exam",
        year=2024,
        paper_code="55/1/1",
        subject="Physics",
        transformation_input=t_in,
    )
    contexts = []
    if with_context:
        contexts.append(
            {
                "schema_version": "1.0.0",
                "context_id": CTX_ID,
                "context_type": "case_study",
                "title": "Optical Fibres",
                "language": "en",
                "body_markdown": "Optical fibres work on Total Internal Reflection.",
                "has_latex": False,
                "tables": [{"headers": ["Layer", "n"], "rows": [["Core", "1.48"]]}],
                "source_reference": {
                    "raw_file_id": RAW_FILE_ID,
                    "s3_bucket": t_in.s3_bucket,
                    "s3_key": t_in.s3_key,
                    "raw_sha256": RAW_SHA,
                    "page_number": 2,
                },
            }
        )

    q_id = "11111111-1111-4111-8111-111111111101"
    question = {
        "schema_version": "1.0.0",
        "question_id": q_id,
        "context_id": CTX_ID if with_context else None,
        "exam_context": {
            "exam_category": "school_board",
            "exam_name": "cbse-class-12",
            "year": 2024,
            "section_name": "Section A",
            "question_number": "1",
        },
        "taxonomy": {
            "subject": "Physics",
            "chapter": "Current Electricity",
            "micro_concepts": ["Ohm's Law", "Resistivity"],
        },
        "question_type": "mcq_single",
        "language": "en",
        "content": {"stem": "What is the total resistance $R$ of the coil?", "has_latex": True},
        "options": [
            {"label": "A", "text": "$4\\rho ND / d^2$"},
            {"label": "B", "text": "$8\\rho ND / d^2$"},
            {"label": "C", "text": "$2\\rho ND / d^2$"},
            {"label": "D", "text": "$12\\rho ND / d^2$"},
        ],
        "answer": (
            {"is_dropped": False, "correct_option_labels": ["A"]}
            if with_answer_key
            else {"is_dropped": False}
        ),
        "explanation": {
            "solution_markdown": "Use $R = \\rho L / A$.",
            "shortcut_method": None,
            "provenance": "subject_expert",
        },
        "metadata": {
            "difficulty": "medium",
            "blooms_level": "apply",
            "estimated_time_seconds": 90,
            "marking_scheme": {"positive_marks": 1, "negative_marks": 0},
        },
        "source_reference": {
            "raw_file_id": RAW_FILE_ID,
            "s3_bucket": t_in.s3_bucket,
            "s3_key": t_in.s3_key,
            "raw_sha256": RAW_SHA,
            "page_number": 2,
        },
        "validation": {"status": "unverified", "confidence_score": 0.85, "issues": []},
    }

    answer_keys = []
    if with_answer_key:
        answer_keys.append(
            {
                "schema_version": "1.0.0",
                "answer_key_id": "eeeeeeee-eeee-4eee-8eee-eeeeeeeee001",
                "exam_name": "cbse-class-12",
                "year": 2024,
                "key_type": "official_final",
                "is_canonical": True,
                "source_reference": {
                    "raw_file_id": RAW_FILE_ID,
                    "s3_bucket": t_in.s3_bucket,
                    "s3_key": t_in.s3_key,
                    "raw_sha256": RAW_SHA,
                },
                "entries": [
                    {"question_number": "1", "is_dropped": False, "correct_option_labels": ["A"]}
                ],
            }
        )

    critic = CriticVerificationResult(
        question_id=q_id,
        independent_answer="A",
        extracted_answer="A" if with_answer_key else None,
        answers_match=True if with_answer_key else None,
        verification_status=critic_status,  # type: ignore[arg-type]
        reasoning_summary="Derived R = 4*rho*N*D / d^2.",
        confidence_score=0.99,
        requires_human_review=(critic_status != "verified"),
    )

    tr = TransformationResult(
        original_source="Physics-SQP.pdf",
        questions=[question],
        shared_contexts=contexts,
        answer_keys=answer_keys,
        status="success",
    )
    return DataExtractionResult(
        original_source="Physics-SQP.pdf",
        route_taken="docling_pdf",
        metadata_result=meta,
        transformation_result=tr,
        questions=[question],
        shared_contexts=contexts,
        answer_keys=answer_keys,
        critic_verifications=[critic],
        extraction_mode="gemini_transformer",
        status="success",
    )


def test_successful_mapping_and_insertion_with_multiple_options(
    pg_test_session: Session,
) -> None:
    loader = ExtractionDatabaseLoader()
    res = _sample_extraction_result(with_answer_key=True, critic_status="verified")
    summary = loader.load_extraction_result(pg_test_session, res)

    assert summary.status == "success"
    assert summary.inserted_questions == 1
    assert summary.inserted_options == 4
    assert summary.inserted_answer_keys == 1
    assert summary.inserted_answer_key_entries == 1

    stored_q = pg_test_session.execute(select(Question)).scalar_one()
    assert stored_q.validation_status == "verified"
    assert stored_q.source_page_number == 2

    opts = pg_test_session.execute(
        select(QuestionOption).where(QuestionOption.question_id == stored_q.question_id)
    ).scalars().all()
    assert len(opts) == 4
    correct = [o.option_label for o in opts if o.is_correct]
    assert correct == ["A"]


def test_missing_answer_keys_and_critic_statuses(pg_test_session: Session) -> None:
    loader = ExtractionDatabaseLoader()
    res = _sample_extraction_result(
        with_answer_key=False, critic_status="requires_human_review"
    )
    summary = loader.load_extraction_result(pg_test_session, res)

    assert summary.status == "success"
    assert summary.inserted_questions == 1
    assert summary.inserted_answer_keys == 0

    stored_q = pg_test_session.execute(select(Question)).scalar_one()
    assert stored_q.validation_status == "unverified"
    assert any(
        isinstance(item, dict) and "critic_verification" in item
        for item in stored_q.validation_issues
    )
    opts = pg_test_session.execute(select(QuestionOption)).scalars().all()
    assert all(not o.is_correct for o in opts)


def test_shared_contexts_mapping_and_insertion(pg_test_session: Session) -> None:
    loader = ExtractionDatabaseLoader()
    res = _sample_extraction_result(with_context=True)
    summary = loader.load_extraction_result(pg_test_session, res)

    assert summary.status == "success"
    assert summary.inserted_shared_contexts == 1
    ctx = pg_test_session.execute(select(SharedContext)).scalar_one()
    stored_q = pg_test_session.execute(select(Question)).scalar_one()
    assert stored_q.context_id == ctx.context_id


def test_duplicate_processing_is_skipped(pg_test_session: Session) -> None:
    loader = ExtractionDatabaseLoader()
    res = _sample_extraction_result()

    first = loader.load_extraction_result(pg_test_session, res)
    assert first.inserted_questions == 1

    second = loader.load_extraction_result(pg_test_session, res)
    assert second.status == "skipped"
    assert second.inserted_questions == 0
    assert second.skipped_questions == 1


def test_transaction_rollback_on_failure(pg_test_session: Session) -> None:
    loader = ExtractionDatabaseLoader()
    res = _sample_extraction_result()
    bundle = loader.mapper.map_result(res)
    # Force an invalid enum/constraint length error on question_type (exceeds String(32))
    bundle.questions[0].question_type = "x" * 100

    summary = loader.load_bundle(pg_test_session, bundle)
    assert summary.status == "error"
    assert len(summary.errors) == 1
    # Verify rollback left zero orphaned papers or questions in the session
    assert pg_test_session.execute(select(ExamPaper)).scalars().all() == []
    assert pg_test_session.execute(select(Question)).scalars().all() == []


def test_real_pdf_extraction_result_loads_and_retrieves(
    pg_test_session: Session,
) -> None:
    """Verify the real Physics-SQP.pdf extraction_result.json maps, loads, and retrieves cleanly."""
    sample_path = (
        Path(__file__).resolve().parents[1] / "sample_data" / "extraction_result.json"
    )
    assert sample_path.exists()
    real_res = DataExtractionResult.model_validate_json(
        sample_path.read_text(encoding="utf-8")
    )

    loader = ExtractionDatabaseLoader()
    summary = loader.load_extraction_result(pg_test_session, real_res)
    assert summary.status == "success"
    assert summary.inserted_questions == 9
    assert summary.inserted_options == 36

    stored_questions = pg_test_session.execute(select(Question)).scalars().all()
    assert len(stored_questions) == 9
