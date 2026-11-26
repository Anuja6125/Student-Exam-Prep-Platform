"""Pydantic I/O schemas for the Phase 11 Question Transformation Agent."""

from typing import Any, Literal

from pydantic import BaseModel, Field

TransformationStatus = Literal["success", "partial", "empty", "unavailable", "error"]


class TransformationMetadataInput(BaseModel):
    """Authoritative exam and S3 source metadata preserved during transformation."""

    exam_category: Literal["school_board", "college_entrance", "central_govt", "state_govt"] = (
        "college_entrance"
    )
    exam_name: str = "unknown-exam"
    exam_stage: str | None = None
    year: int = 2024
    shift: str | None = None
    paper_code: str | None = None
    subject: str = "General"
    language: str = "en"

    # Authoritative permanent-storage provenance (from storage.stored_files)
    raw_file_id: str = "00000000-0000-4000-8000-000000000000"
    s3_bucket: str = "exam-prep-datalake-c259b675"
    s3_key: str = "raw/unassigned/unknown.pdf"
    s3_version_id: str | None = None
    raw_sha256: str = "0" * 64
    extracted_json_file_id: str | None = None


class ValidationFailureRecord(BaseModel):
    """Captures any transformed item rejected by deterministic JSON Schema validation."""

    item_kind: Literal["question", "shared_context", "answer_key"]
    item_index: int
    question_number: str | None = None
    errors: list[str] = Field(default_factory=list)
    raw_item: dict[str, Any] = Field(default_factory=dict)


class TransformationResult(BaseModel):
    """Standardized output of QuestionTransformationAgent."""

    original_source: str
    questions: list[dict[str, Any]] = Field(default_factory=list)
    shared_contexts: list[dict[str, Any]] = Field(default_factory=list)
    answer_keys: list[dict[str, Any]] = Field(default_factory=list)
    rejected_items: list[ValidationFailureRecord] = Field(default_factory=list)
    unmatched_answer_entries: list[str] = Field(default_factory=list)
    uncertainty_flags: list[str] = Field(default_factory=list)
    agent_used: bool = False
    agent_available: bool = False
    status: TransformationStatus
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
