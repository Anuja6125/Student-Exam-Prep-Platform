"""Pydantic schemas for Student Telemetry, Observable Diagnostics & Longitudinal Memory."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field, field_validator


RootCauseCategory = Literal[
    "conceptual_gap",
    "formula_misapplication",
    "calculation_error",
    "misreading_question",
    "time_pressure_related",
    "unclassified",
]

MasteryLevel = Literal["novice", "learning", "competent", "mastered"]
AccuracyMomentum = Literal["improving", "declining", "stable", "neutral"]
RecommendationType = Literal[
    "prerequisite_remediation",
    "decay_revision",
    "targeted_quiz",
    "time_management",
]
RecommendationUrgency = Literal["high", "medium", "low"]


class QuestionAttemptTelemetryInput(BaseModel):
    """Client-provided behavioral telemetry for a single question attempt."""

    question_id: uuid.UUID
    first_selected_answer: str | None = None
    final_submitted_answer: str | None = None
    answer_change_count: int = Field(default=0, ge=0)
    time_spent_seconds: float = Field(default=0.0, ge=0.0)
    is_skipped: bool = False
    marked_for_review: bool = False
    answered_after_review: bool = False

    opened_at: datetime | None = None
    first_answered_at: datetime | None = None
    last_changed_at: datetime | None = None


class TestTelemetrySubmissionInput(BaseModel):
    """Telemetry payload for an entire completed test or quiz."""

    __test__ = False
    test_id: uuid.UUID
    student_id: str = Field(..., min_length=1, max_length=128)
    subject: str = Field(default="Physics", min_length=1, max_length=128)
    chapter: str | None = None
    blueprint_id: str | None = None
    started_at: datetime
    submitted_at: datetime | None = None
    total_duration_seconds: float | None = None
    time_limit_seconds: float | None = None
    questions: list[QuestionAttemptTelemetryInput] = Field(default_factory=list)


class QuestionTelemetryDetail(BaseModel):
    """Detailed evaluated question record including diagnostics and error root-cause."""

    question_id: uuid.UUID
    question_type: str
    subject_name: str
    chapter_name: str | None = None
    concept_name: str | None = None
    time_spent_seconds: float
    first_selected_answer: str | None = None
    final_submitted_answer: str | None = None
    answer_change_count: int
    is_skipped: bool
    is_correct: bool
    marked_for_review: bool
    answered_after_review: bool
    is_guesswork: bool
    is_under_time_pressure: bool
    error_category: RootCauseCategory | None = None
    error_reasoning: str | None = None


class TestAttemptSummary(BaseModel):
    """Immutable summary of a completed test attempt."""

    __test__ = False
    attempt_id: uuid.UUID
    test_id: uuid.UUID
    student_id: str
    blueprint_id: str | None = None
    subject: str
    chapter: str | None = None
    started_at: datetime
    submitted_at: datetime
    total_questions: int
    attempted_count: int
    correct_count: int
    incorrect_count: int
    unanswered_count: int
    score: float
    max_score: float
    accuracy_percent: float
    total_time_spent_seconds: float
    time_pressure_accuracy_percent: float | None = None
    guesswork_count: int
    already_submitted: bool = False


class ConceptMasteryItem(BaseModel):
    """Longitudinal concept mastery state."""

    concept_name: str
    subject_name: str
    chapter_name: str | None = None
    total_attempts: int
    correct_attempts: int
    accuracy_percent: float
    mastery_level: MasteryLevel
    last_practiced_at: datetime
    decay_alert: bool
    repeated_error_count: int
    last_error_category: RootCauseCategory | None = None
    foundational_prerequisite_ids: list[str] = Field(default_factory=list)


class StudentProfileResponse(BaseModel):
    """Longitudinal student memory profile response."""

    student_id: str
    display_name: str | None = None
    created_at: datetime
    updated_at: datetime
    overall_attempts_count: int
    overall_questions_attempted: int
    overall_correct_count: int
    overall_accuracy_percent: float
    average_time_per_question_seconds: float
    strong_concepts: list[str] = Field(default_factory=list)
    weak_concepts: list[str] = Field(default_factory=list)
    decay_alerts: list[str] = Field(default_factory=list)
    inferred_diagnostics: dict[str, Any] = Field(default_factory=dict)


class GuessworkDiagnostics(BaseModel):
    """Observable guesswork metrics based on response duration and option hesitation."""

    detected_guesswork_attempts: int = 0
    guesswork_rate_percent: float = 0.0
    rapid_response_threshold_seconds: float = 15.0


class TimePressureDiagnostics(BaseModel):
    """Observable time-pressure degradation indicators."""

    time_pressure_attempts: int = 0
    time_pressure_accuracy_percent: float = 0.0
    normal_pace_accuracy_percent: float = 0.0
    accuracy_degradation_percent: float = 0.0


class StudentDiagnosticsResponse(BaseModel):
    """Observable performance diagnostics for a student."""

    student_id: str
    overall_accuracy_percent: float
    subject_accuracy: dict[str, float] = Field(default_factory=dict)
    chapter_accuracy: dict[str, float] = Field(default_factory=dict)
    concept_accuracy: dict[str, float] = Field(default_factory=dict)
    average_time_per_question_seconds: float
    recent_accuracy_momentum: AccuracyMomentum
    guesswork: GuessworkDiagnostics
    time_pressure: TimePressureDiagnostics
    error_breakdown: dict[RootCauseCategory, int] = Field(default_factory=dict)
    repeated_mistakes: list[dict[str, Any]] = Field(default_factory=list)


class RecommendationItem(BaseModel):
    """Grounded learning recommendation backed by Knowledge Graph prerequisites and telemetry."""

    recommendation_type: RecommendationType
    target_concept: str
    subject: str
    chapter: str | None = None
    urgency: RecommendationUrgency
    reason: str
    prerequisite_concepts: list[str] = Field(default_factory=list)
    suggested_action: str


class StudentRecommendationsResponse(BaseModel):
    """Actionable recommendations for a student."""

    student_id: str
    total_recommendations: int
    recommendations: list[RecommendationItem] = Field(default_factory=list)
    generated_at: datetime
