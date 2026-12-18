"""Pydantic schemas for the Dynamic Mock Exam & Adaptive Quiz Engine (`/api/v1/mock-tests`)."""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field, field_validator


class ChapterAvailabilityItem(BaseModel):
    """Chapter-level question eligibility breakdown under a subject."""

    chapter: str
    eligible_questions: int = 0
    total_questions: int = 0


class SubjectAvailabilityItem(BaseModel):
    """Subject-level question eligibility breakdown."""

    subject: str
    eligible_questions: int = 0
    total_questions: int = 0
    chapters: list[ChapterAvailabilityItem] = Field(default_factory=list)


class MockTestAvailabilityResponse(BaseModel):
    """Response payload for `GET /api/v1/mock-tests/available`."""

    total_questions_in_db: int = 0
    eligible_questions: int = 0
    ineligible_questions: int = 0
    ineligibility_reasons: dict[str, int] = Field(default_factory=dict)
    subjects: list[SubjectAvailabilityItem] = Field(default_factory=list)
    message: str


class MockTestGenerateRequest(BaseModel):
    """Request payload for `POST /api/v1/mock-tests/generate`."""

    subject: str = Field(..., min_length=1, max_length=120)
    chapter: str | None = Field(default=None, max_length=200)
    question_count: int = Field(default=5, ge=1, le=100)
    duration_minutes: int | None = Field(default=None, ge=1, le=300)

    @field_validator("subject")
    @classmethod
    def clean_subject(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("subject must not be blank.")
        return cleaned

    @field_validator("chapter")
    @classmethod
    def clean_chapter(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or cleaned.lower() in {"all", "all chapters"}:
            return None
        return cleaned


class MockTestOptionPublic(BaseModel):
    """Student-facing option without revealing `is_correct`."""

    option_label: str
    option_text: str


class MockTestSharedContextPublic(BaseModel):
    """Optional passage/context shared across one or more test items."""

    title: str | None = None
    body_markdown: str
    has_latex: bool = False


class MockTestAssetPublic(BaseModel):
    """Student-facing verified visual asset for an image-based question."""

    asset_id: uuid.UUID
    role: str = "stem"
    url: str
    display_order: int = 1


class MockTestQuestionPublic(BaseModel):
    """Student-facing test question strictly omitting answer keys and solutions."""

    question_id: uuid.UUID
    question_number: int
    question_type: str
    subject: str
    chapter: str | None = None
    section_id: str | None = None
    section_name: str | None = None
    stem_markdown: str
    has_latex: bool = False
    format_data: dict[str, Any] = Field(default_factory=dict)
    shared_context: MockTestSharedContextPublic | None = None
    positive_marks: float = 4.0
    negative_marks: float = 0.0
    options: list[MockTestOptionPublic] = Field(default_factory=list)
    assets: list[MockTestAssetPublic] = Field(default_factory=list)


class MockTestSectionPublic(BaseModel):
    """Section specification inside a student-facing mock test session."""

    section_id: str
    section_name: str
    subject: str
    question_count: int
    positive_marks: float
    negative_marks: float
    is_compulsory: bool = True
    attempt_limit: int | None = None


class MockTestSessionResponse(BaseModel):
    """Response payload for `POST /generate` and `GET /{test_id}`."""

    test_id: uuid.UUID
    subject: str
    chapter: str | None = None
    blueprint_id: str | None = None
    blueprint_name: str | None = None
    requested_question_count: int
    question_count: int
    duration_seconds: int
    started_at: datetime
    submitted: bool = False
    notice: str | None = None
    coverage_warning: str | None = None
    sections: list[MockTestSectionPublic] = Field(default_factory=list)
    questions: list[MockTestQuestionPublic] = Field(default_factory=list)


class MockTestAnswerInput(BaseModel):
    """Single student response for one test question with optional behavioral telemetry."""

    question_id: uuid.UUID
    selected_options: list[str] | None = None
    numerical_answer: float | str | None = None

    # Behavioral Telemetry Fields (Observable)
    first_selected_answer: str | None = None
    answer_change_count: int = Field(default=0, ge=0)
    time_spent_seconds: float = Field(default=0.0, ge=0.0)
    marked_for_review: bool = False
    answered_after_review: bool = False
    opened_at: datetime | None = None
    first_answered_at: datetime | None = None
    last_changed_at: datetime | None = None

    @field_validator("numerical_answer", mode="before")
    @classmethod
    def normalize_numerical_input(cls, value: Any) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("numerical_answer cannot be a boolean.")
        if isinstance(value, (int, float)):
            num = float(value)
        elif isinstance(value, str):
            trimmed = value.strip()
            if not trimmed:
                return None
            num = float(trimmed)
        else:
            raise ValueError("numerical_answer must be a valid number.")
        if not math.isfinite(num):
            raise ValueError("numerical_answer must be a finite number.")
        return num


class MockTestSubmitRequest(BaseModel):
    """Request payload for `POST /api/v1/mock-tests/{test_id}/submit`."""

    responses: list[MockTestAnswerInput] = Field(default_factory=list)
    student_id: str | None = None
    started_at: datetime | None = None
    total_duration_seconds: float | None = None


class QuestionResultFeedback(BaseModel):
    """Per-question evaluation details returned only after submission."""

    question_id: uuid.UUID
    question_number: int
    question_type: str
    subject: str
    chapter: str | None = None
    section_id: str | None = None
    stem_markdown: str
    options: list[MockTestOptionPublic] = Field(default_factory=list)
    status: Literal["correct", "incorrect", "unanswered"]
    student_response: str | None = None
    correct_answer: str
    positive_marks: float
    negative_marks: float
    marks_awarded: float
    explanation_markdown: str | None = None
    explanation_provenance: str | None = None


class SectionResultFeedback(BaseModel):
    """Section-wise score and accuracy breakdown after submission."""

    section_id: str
    section_name: str
    subject: str
    total_questions: int
    attempted_count: int
    correct_count: int
    incorrect_count: int
    score: float
    max_score: float
    accuracy_percent: float


class MockTestResultResponse(BaseModel):
    """Response payload for `POST /{test_id}/submit` and `GET /{test_id}/results`."""

    test_id: uuid.UUID
    subject: str
    chapter: str | None = None
    blueprint_id: str | None = None
    submitted_at: datetime
    already_submitted: bool = False
    total_questions: int
    attempted_count: int
    correct_count: int
    incorrect_count: int
    unanswered_count: int
    score: float
    max_score: float
    accuracy_percent: float
    section_feedback: list[SectionResultFeedback] = Field(default_factory=list)
    question_feedback: list[QuestionResultFeedback] = Field(default_factory=list)


# --- Phase 2 Step 3 Additions ---


class BlueprintListResponse(BaseModel):
    """Response payload for `GET /api/v1/mock-tests/blueprints`."""

    total_blueprints: int
    blueprints: list[dict[str, Any]] = Field(default_factory=list)


class MockTestGenerateBlueprintRequest(BaseModel):
    """Request payload for `POST /api/v1/mock-tests/generate-blueprint`."""

    blueprint_id: str
    subject: str | None = None
    chapter: str | None = None
    randomize_order: bool = True


class SyntheticTwinGenerateRequest(BaseModel):
    """Request payload for generating a synthetic twin question."""

    original_question_id: uuid.UUID | None = None
    stem: str
    concept_name: str
    subject: str = "Physics"
    question_type: str = "mcq_single"
    options: list[dict[str, str]] = Field(default_factory=list)
    original_answer: str | None = None
    deliberately_corrupt_answer: bool = False


class SyntheticTwinResponse(BaseModel):
    """Response payload for synthetic twin generation and Critic gate."""

    is_verified: bool
    status: str  # "verified", "rejected_by_critic", "generation_failed"
    rejection_reason: str | None = None
    synthetic_question: dict[str, Any] | None = None
    critic_confidence: float | None = None


class AdaptiveQuizGenerateRequest(BaseModel):
    """Request payload for adaptive quiz generation."""

    subject: str = "Physics"
    weak_concept_names: list[str] = Field(default_factory=list)
    weak_chapter_names: list[str] = Field(default_factory=list)
    remediation_mode: bool = False
    question_count: int = Field(default=5, ge=1, le=25)
    duration_minutes: int | None = None


class AdaptiveQuizResponse(BaseModel):
    """Response payload for adaptive quiz session."""

    session: MockTestSessionResponse
    adaptive_plan: dict[str, Any]
