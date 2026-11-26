"""Pydantic DTOs for Phase 14 database mapping and loading."""

from decimal import Decimal
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field


class MappedOptionRecord(BaseModel):
    option_label: str
    option_text: str
    is_correct: bool = False
    display_order: int


class MappedQuestionRecord(BaseModel):
    question_id: uuid.UUID
    context_id: uuid.UUID | None = None
    question_number: str
    display_order: int
    section_name: str
    subject_name: str
    chapter_name: str | None = None
    micro_concepts: list[str] = Field(default_factory=list)
    question_type: str
    language_code: str = "en"
    stem_markdown: str
    has_latex: bool = False
    format_data: dict[str, Any] = Field(default_factory=dict)
    answer_payload: dict[str, Any] = Field(default_factory=dict)
    difficulty: str = "medium"
    blooms_level: str = "understand"
    estimated_time_seconds: int | None = None
    positive_marks: Decimal = Decimal("1.00")
    negative_marks: Decimal = Decimal("0.00")
    internal_choice_group: str | None = None
    content_hash: str
    source_page_number: int | None = None
    validation_status: str = "unverified"
    confidence_score: Decimal | None = None
    validation_issues: list[Any] = Field(default_factory=list)
    options: list[MappedOptionRecord] = Field(default_factory=list)
    explanation_markdown: str | None = None
    explanation_shortcut: str | None = None
    explanation_provenance: str | None = None


class MappedSharedContextRecord(BaseModel):
    context_id: uuid.UUID
    context_type: str
    title: str | None = None
    language_code: str = "en"
    body_markdown: str
    has_latex: bool = False
    tables_json: list[Any] = Field(default_factory=list)
    source_page_number: int | None = None


class MappedAnswerKeyEntryRecord(BaseModel):
    question_number: str
    is_dropped: bool = False
    correct_option_labels: list[str] | None = None
    numerical_answer: dict[str, Any] | None = None
    remarks: str | None = None


class MappedAnswerKeyRecord(BaseModel):
    answer_key_id: uuid.UUID
    key_type: str
    is_canonical: bool = False
    entries: list[MappedAnswerKeyEntryRecord] = Field(default_factory=list)


class MappedPaperBundle(BaseModel):
    """Normalized database-ready representation of a DataExtractionResult."""

    raw_file_id: uuid.UUID
    s3_bucket: str
    s3_key: str
    s3_version_id: str | None = None
    raw_sha256: str
    original_filename: str

    exam_category_code: str
    exam_code: str
    exam_name: str
    exam_year: int
    exam_stage: str | None = None
    shift_name: str | None = None
    paper_code: str | None = None
    paper_title: str
    primary_language: str = "en"
    subject_name: str

    shared_contexts: list[MappedSharedContextRecord] = Field(default_factory=list)
    questions: list[MappedQuestionRecord] = Field(default_factory=list)
    answer_keys: list[MappedAnswerKeyRecord] = Field(default_factory=list)
    mapping_warnings: list[str] = Field(default_factory=list)


class DatabaseLoadSummary(BaseModel):
    """Summary returned by ExtractionDatabaseLoader.load()."""

    paper_id: uuid.UUID | None = None
    raw_file_id: uuid.UUID | None = None
    inserted_shared_contexts: int = 0
    skipped_shared_contexts: int = 0
    inserted_questions: int = 0
    skipped_questions: int = 0
    failed_questions: int = 0
    inserted_options: int = 0
    inserted_answer_keys: int = 0
    inserted_answer_key_entries: int = 0
    status: Literal["success", "partial", "skipped", "error"]
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
