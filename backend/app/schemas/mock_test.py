"""Pydantic schemas for the MVP Mock Test Engine API (`/api/v1/mock-tests`)."""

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


class MockTestQuestionPublic(BaseModel):
    """Student-facing test question strictly omitting answer keys and solutions."""

    question_id: uuid.UUID
    question_number: int
    question_type: str
    subject: str
    chapter: str | None = None
    stem_markdown: str
    has_latex: bool = False
    format_data: dict[str, Any] = Field(default_factory=dict)
    shared_context: MockTestSharedContextPublic | None = None
    positive_marks: float = 4.0
    negative_marks: float = 0.0
    options: list[MockTestOptionPublic] = Field(default_factory=list)


class MockTestSessionResponse(BaseModel):
    """Response payload for `POST /generate` and `GET /{test_id}`."""

    test_id: uuid.UUID
    subject: str
    chapter: str | None = None
    requested_question_count: int
    question_count: int
    duration_seconds: int
    started_at: datetime
    submitted: bool = False
    notice: str | None = None
    questions: list[MockTestQuestionPublic] = Field(default_factory=list)


class MockTestAnswerInput(BaseModel):
    """Single student response for one test question."""

    question_id: uuid.UUID
    selected_options: list[str] | None = None
    numerical_answer: float | str | None = None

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


class QuestionResultFeedback(BaseModel):
    """Per-question evaluation details returned only after submission."""

    question_id: uuid.UUID
    question_number: int
    question_type: str
    subject: str
    chapter: str | None = None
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


class MockTestResultResponse(BaseModel):
    """Response payload for `POST /{test_id}/submit` and `GET /{test_id}/results`."""

    test_id: uuid.UUID
    subject: str
    chapter: str | None = None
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
    question_feedback: list[QuestionResultFeedback] = Field(default_factory=list)
