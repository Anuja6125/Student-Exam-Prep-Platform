"""Unified Pydantic data contracts for the Document Intelligence Agent."""

from __future__ import annotations

from typing import Literal
import uuid

from pydantic import BaseModel, Field, field_validator


class QuestionPageSpan(BaseModel):
    """Normalized [x0, y0, x1, y1] boundary of a question on a specific 1-indexed PDF page."""

    page_number: int = Field(..., ge=1)
    bbox: list[float] = Field(..., min_length=4, max_length=4)

    @field_validator("bbox")
    @classmethod
    def validate_bbox(cls, v: list[float]) -> list[float]:
        x0, y0, x1, y1 = v
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ValueError(f"Normalized bbox must be within 0..1 with x0<x1 and y0<y1, got {v}")
        return v


class MathAssetPayload(BaseModel):
    """Equation provenance and optional LaTeX payload."""

    math_asset_id: uuid.UUID | None = None
    raw_file_id: uuid.UUID
    stored_file_id: uuid.UUID
    source_sha256: str = Field(..., min_length=64, max_length=64)
    equation_order: int = Field(..., ge=1)
    source_page_number: int = Field(..., ge=1)
    bbox: list[float] = Field(..., min_length=4, max_length=4)
    coordinate_space: Literal["normalized"] = "normalized"
    dpi: int = 200
    latex: str | None = None
    extraction_method: Literal["pymupdf_crop", "vision_crop", "ocr_math"] = "pymupdf_crop"
    latex_verification_status: Literal["needs_review", "verified", "rejected"] = "needs_review"
    verification_status: Literal["needs_review", "verified", "rejected"] = "needs_review"


class ExtractedAnswerPayload(BaseModel):
    """Answer-key payload extracted independently from CriticSolverAgent."""

    correct_option_labels: list[str] = Field(default_factory=list)
    numerical_exact: float | None = None
    numerical_min: float | None = None
    numerical_max: float | None = None
    explanation: str | None = None
    source: str = "answer_key_extractor"


class QuestionStageStatus(BaseModel):
    """Independent per-stage completion flags for safe, granular resume."""

    text_extracted: bool = False
    visual_detection_done: bool = False
    visual_assets_done: bool = False
    answer_key_done: bool = False
    critic_done: bool = False


class UnifiedQuestionRecord(BaseModel):
    """Unified question contract shared across ingestion, math, diagram, critic, and mock services."""

    question_id: uuid.UUID
    question_number: int | None = None
    representation: Literal["text_only", "image_based"] = "text_only"
    page_spans: list[QuestionPageSpan] = Field(default_factory=list)
    stem_markdown: str = ""
    math_assets: list[MathAssetPayload] = Field(default_factory=list)
    visual_asset_ids: list[uuid.UUID] = Field(default_factory=list)
    options: list[dict[str, str]] = Field(default_factory=list)
    extracted_answer: ExtractedAnswerPayload | None = None
    stage_status: QuestionStageStatus = Field(default_factory=QuestionStageStatus)
    academic_status: Literal["unverified", "auto_validated", "verified", "rejected"] = "unverified"


class DocumentExtractionPackage(BaseModel):
    """Top-level document extraction contract."""

    schema_version: str = "2.0.0"
    raw_file_id: uuid.UUID
    s3_key: str
    sha256_checksum: str
    total_pages: int = Field(..., ge=1)
    questions: list[UnifiedQuestionRecord] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
