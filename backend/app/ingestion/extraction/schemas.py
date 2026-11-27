"""Schemas for Phase 13 Deterministic Metadata Extraction and Data Extraction Agent."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.ingestion.critic.schemas import CriticVerificationResult
from app.ingestion.transformers.schemas import (
    TransformationMetadataInput,
    TransformationResult,
    ValidationFailureRecord,
)

ExamCategoryLiteral = Literal[
    "school_board", "college_entrance", "central_govt", "state_govt"
]

MetadataFieldProvenance = Literal[
    "caller",
    "first_page",
    "filename",
    "document_headers",
    "default",
    "unresolved",
]


class ExtractedMarkingScheme(BaseModel):
    """Deterministically extracted marking rules from paper instructions."""

    positive_marks: float | None = None
    negative_marks: float | None = None
    raw_text: str | None = None


class MetadataConflict(BaseModel):
    """Records a discrepancy between two metadata sources (e.g., filename vs. first page)."""

    field_name: str
    chosen_value: Any
    chosen_source: MetadataFieldProvenance
    conflicting_value: Any
    conflicting_source: MetadataFieldProvenance
    message: str


class MetadataExtractionResult(BaseModel):
    """Additive deterministic metadata extraction result with Phase 11 compatibility."""

    exam_category: ExamCategoryLiteral | None = None
    exam_name: str | None = None
    exam_stage: str | None = None
    year: int | None = None
    shift: str | None = None
    paper_code: str | None = None
    subject: str | None = None
    section_headings: list[str] = Field(default_factory=list)
    marking_scheme: ExtractedMarkingScheme | None = None

    field_provenance: dict[str, MetadataFieldProvenance] = Field(default_factory=dict)
    conflicts: list[MetadataConflict] = Field(default_factory=list)
    uncertainty_flags: list[str] = Field(default_factory=list)
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)

    # Ready-to-use input for Phase 11 QuestionTransformationAgent.transform()
    transformation_input: TransformationMetadataInput


class DataExtractionResult(BaseModel):
    """End-to-end output of ParserDispatcher -> MetadataExtractor -> DataExtractionAgent -> CriticSolverAgent."""

    original_source: str
    route_taken: str
    metadata_result: MetadataExtractionResult
    transformation_result: TransformationResult
    questions: list[dict[str, Any]] = Field(default_factory=list)
    shared_contexts: list[dict[str, Any]] = Field(default_factory=list)
    answer_keys: list[dict[str, Any]] = Field(default_factory=list)
    critic_verifications: list[CriticVerificationResult] = Field(default_factory=list)
    rejected_items: list[ValidationFailureRecord] = Field(default_factory=list)
    uncertainty_flags: list[str] = Field(default_factory=list)
    extraction_mode: Literal[
        "gemini_transformer",
        "deterministic_fallback",
        "local_pymupdf",
        "local_paddleocr",
        "local_ollama",
        "empty",
        "error",
    ]
    status: Literal["success", "partial", "empty", "error"]
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
