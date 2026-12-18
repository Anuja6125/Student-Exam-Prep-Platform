"""Unit tests for Document Intelligence foundation: models and Pydantic contracts."""

from __future__ import annotations

import uuid

import pytest

from app.ingestion.schemas.document_contract import (
    DocumentExtractionPackage,
    ExtractedAnswerPayload,
    MathAssetPayload,
    QuestionPageSpan,
    QuestionStageStatus,
    UnifiedQuestionRecord,
)
from app.models.exam_data import DocumentProcessingRun, QuestionMathAsset


def test_question_page_span_rejects_invalid_bbox():
    with pytest.raises(ValueError):
        QuestionPageSpan(page_number=1, bbox=[0.6, 0.2, 0.4, 0.8])


def test_independent_stage_status_does_not_skip_on_verified_academic_status():
    q = UnifiedQuestionRecord(
        question_id=uuid.uuid4(),
        question_number=17,
        representation="image_based",
        page_spans=[
            QuestionPageSpan(page_number=11, bbox=[0.05, 0.316, 0.95, 0.976]),
            QuestionPageSpan(page_number=12, bbox=[0.05, 0.03, 0.95, 0.19]),
        ],
        academic_status="verified",
        stage_status=QuestionStageStatus(
            text_extracted=True,
            visual_detection_done=True,
            visual_assets_done=False,
            answer_key_done=True,
            critic_done=True,
        ),
        extracted_answer=ExtractedAnswerPayload(correct_option_labels=["D"]),
    )
    assert q.academic_status == "verified"
    assert q.stage_status.visual_detection_done is True
    assert q.stage_status.visual_assets_done is False
    assert len(q.page_spans) == 2


def test_document_extraction_package_and_orm_tables():
    raw_id = uuid.uuid4()
    stored_id = uuid.uuid4()
    math_payload = MathAssetPayload(
        raw_file_id=raw_id,
        stored_file_id=stored_id,
        source_sha256="a" * 64,
        equation_order=1,
        source_page_number=11,
        bbox=[0.1, 0.2, 0.4, 0.3],
        latex=r"B = \frac{\mu_0 I r}{2\pi a^2}",
    )
    pkg = DocumentExtractionPackage(
        raw_file_id=raw_id,
        s3_key="raw/college_entrance/jee-main/2024/sample.pdf",
        sha256_checksum="a" * 64,
        total_pages=24,
        questions=[
            UnifiedQuestionRecord(
                question_id=uuid.uuid4(),
                math_assets=[math_payload],
            )
        ],
    )
    assert pkg.schema_version == "2.0.0"
    assert pkg.questions[0].math_assets[0].coordinate_space == "normalized"
    assert QuestionMathAsset.__tablename__ == "question_math_assets"
    assert DocumentProcessingRun.__tablename__ == "document_processing_runs"
