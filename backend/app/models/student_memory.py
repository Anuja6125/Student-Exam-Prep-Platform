"""SQLAlchemy ORM models for SEPP Student Telemetry, Diagnostics & Longitudinal Memory."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import uuid

from sqlalchemy import (
    ARRAY,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.exam_data import EXAM_DATA_SCHEMA


class StudentProfile(Base):
    """Longitudinal student memory profile maintaining cumulative performance metrics."""

    __tablename__ = "student_profiles"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    student_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    # Observable Aggregates
    overall_attempts_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overall_questions_attempted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overall_correct_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overall_accuracy_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    average_time_per_question_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    # Inferred Observable Diagnostic State
    inferred_diagnostics: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {
            "guesswork_frequency": 0.0,
            "time_pressure_sensitivity": 0.0,
            "recent_accuracy_momentum": "neutral",
            "strong_subject": None,
            "weak_subject": None,
        },
    )

    test_attempts: Mapped[list[StudentTestAttempt]] = relationship(
        "StudentTestAttempt", back_populates="student_profile", cascade="all, delete-orphan"
    )
    concept_masteries: Mapped[list[StudentConceptMastery]] = relationship(
        "StudentConceptMastery", back_populates="student_profile", cascade="all, delete-orphan"
    )


class StudentTestAttempt(Base):
    """Immutable record of an individual completed mock test or adaptive quiz attempt."""

    __tablename__ = "student_test_attempts"
    __table_args__ = (
        UniqueConstraint("test_id", "submission_hash", name="uq_student_test_submission"),
        Index("ix_student_test_attempts_student", "student_id", "submitted_at"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    student_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.student_profiles.student_id", ondelete="CASCADE"),
        nullable=False,
    )
    test_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    blueprint_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    subject: Mapped[str] = mapped_column(String(128), nullable=False)
    chapter: Mapped[str | None] = mapped_column(String(255), nullable=True)

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    submission_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    # Test Outcome Metrics
    total_questions: Mapped[int] = mapped_column(Integer, nullable=False)
    attempted_count: Mapped[int] = mapped_column(Integer, nullable=False)
    correct_count: Mapped[int] = mapped_column(Integer, nullable=False)
    incorrect_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unanswered_count: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, nullable=False)
    accuracy_percent: Mapped[float] = mapped_column(Float, nullable=False)

    # Time & Behavioral Metrics
    total_time_spent_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    time_pressure_accuracy_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    guesswork_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    student_profile: Mapped[StudentProfile] = relationship(
        "StudentProfile", back_populates="test_attempts"
    )
    question_attempts: Mapped[list[StudentQuestionAttempt]] = relationship(
        "StudentQuestionAttempt", back_populates="test_attempt", cascade="all, delete-orphan"
    )


class StudentQuestionAttempt(Base):
    """Detailed behavioural telemetry for every question attempt."""

    __tablename__ = "student_question_attempts"
    __table_args__ = (
        Index("ix_student_q_attempts_student_q", "student_id", "question_id"),
        Index("ix_student_q_attempts_concept", "primary_concept_name"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    test_attempt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.student_test_attempts.attempt_id", ondelete="CASCADE"),
        nullable=False,
    )
    student_id: Mapped[str] = mapped_column(String(128), nullable=False)
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.questions.question_id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.subjects.subject_id", ondelete="SET NULL"),
        nullable=True,
    )
    chapter_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.chapters.chapter_id", ondelete="SET NULL"),
        nullable=True,
    )
    primary_concept_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    question_type: Mapped[str] = mapped_column(String(64), nullable=False)

    # Behavioral Telemetry Fields
    time_spent_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    first_selected_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    final_submitted_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    answer_change_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_skipped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    marked_for_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    answered_after_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Timestamps
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Inferred Observable Flags
    is_guesswork: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_under_time_pressure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Root-Cause Error Classification
    error_category: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # 'conceptual_gap', 'formula_misapplication', 'calculation_error', 'misreading_question', 'time_pressure_related', 'unclassified'
    error_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)

    test_attempt: Mapped[StudentTestAttempt] = relationship(
        "StudentTestAttempt", back_populates="question_attempts"
    )


class StudentConceptMastery(Base):
    """Longitudinal mastery tracking per student per micro-concept."""

    __tablename__ = "student_concept_mastery"
    __table_args__ = (
        UniqueConstraint("student_id", "concept_name", name="uq_student_concept_mastery"),
        Index("ix_student_concept_mastery_decay", "student_id", "decay_alert"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    mastery_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    student_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.student_profiles.student_id", ondelete="CASCADE"),
        nullable=False,
    )
    concept_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.micro_concepts.micro_concept_id", ondelete="SET NULL"),
        nullable=True,
    )
    concept_name: Mapped[str] = mapped_column(String(255), nullable=False)
    subject_name: Mapped[str] = mapped_column(String(128), nullable=False)
    chapter_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    total_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    correct_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accuracy_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mastery_level: Mapped[str] = mapped_column(
        String(32), nullable=False, default="novice"
    )  # 'novice', 'learning', 'competent', 'mastered'

    last_practiced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decay_alert: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    repeated_error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    foundational_prerequisite_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )

    student_profile: Mapped[StudentProfile] = relationship(
        "StudentProfile", back_populates="concept_masteries"
    )
