"""Student Telemetry, Diagnostics & Longitudinal Memory API Router (`/api/v1/students`)."""

from __future__ import annotations

from typing import Annotated
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.models.exam_data import Question, QuestionOption
from app.models.student_memory import StudentProfile, StudentTestAttempt
from app.schemas.student_memory import (
    StudentDiagnosticsResponse,
    StudentProfileResponse,
    StudentRecommendationsResponse,
    TestAttemptSummary,
    TestTelemetrySubmissionInput,
)
from app.services.telemetry_service import TelemetryService

router = APIRouter(prefix="/students", tags=["student-telemetry"])
_telemetry_service = TelemetryService()


def verify_student_authorization(
    student_id: str,
    x_student_id: Annotated[str | None, Header(alias="X-Student-Id")] = None,
) -> None:
    """Enforce student authorization without treating an unverified header as proof of identity.

    - In production (`APP_ENV=production`), student-specific endpoints fail closed (401)
      until cryptographic identity verification (e.g., Supabase Auth JWT) is integrated.
    - In non-production environments, `X-Student-Id` is mandatory (missing header returns 401)
      and must match the requested `student_id` (mismatch returns 403).
    """
    settings = get_settings()
    if settings.app_env.strip().lower() == "production":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "Student-specific endpoints require verified authentication (e.g., Supabase JWT). "
                "Unverified X-Student-Id headers are not accepted in production."
            ),
        )
    if not x_student_id or not x_student_id.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Student-Id header.",
        )
    if x_student_id.strip() != student_id.strip():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: Cross-student data access is prohibited. Authenticated student is '{x_student_id}' but requested '{student_id}'.",
        )


@router.get(
    "/{student_id}/profile",
    response_model=StudentProfileResponse,
    summary="Get longitudinal student memory profile",
)
def get_student_profile(
    student_id: str,
    db: Session = Depends(get_db),
    x_student_id: Annotated[str | None, Header(alias="X-Student-Id")] = None,
) -> StudentProfileResponse:
    """Fetch persistent student profile with strong/weak concepts and decay alerts."""
    verify_student_authorization(student_id, x_student_id)
    profile = _telemetry_service.get_student_profile(db, student_id)
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Student profile for '{student_id}' does not exist.",
        )
    return profile


@router.get(
    "/{student_id}/diagnostics",
    response_model=StudentDiagnosticsResponse,
    summary="Get observable performance diagnostics",
)
def get_student_diagnostics(
    student_id: str,
    db: Session = Depends(get_db),
    x_student_id: Annotated[str | None, Header(alias="X-Student-Id")] = None,
) -> StudentDiagnosticsResponse:
    """Fetch observable performance diagnostics, guesswork metrics, time-pressure degradation, and error classifications."""
    verify_student_authorization(student_id, x_student_id)
    return _telemetry_service.get_student_diagnostics(db, student_id)


@router.get(
    "/{student_id}/recommendations",
    response_model=StudentRecommendationsResponse,
    summary="Get Knowledge Graph-backed remediation recommendations",
)
def get_student_recommendations(
    student_id: str,
    db: Session = Depends(get_db),
    x_student_id: Annotated[str | None, Header(alias="X-Student-Id")] = None,
) -> StudentRecommendationsResponse:
    """Generate targeted quizzes, prerequisite remediation, and decay alerts based on telemetry."""
    verify_student_authorization(student_id, x_student_id)
    return _telemetry_service.get_student_recommendations(db, student_id)


@router.get(
    "/{student_id}/history",
    response_model=list[TestAttemptSummary],
    summary="Get historical test attempts",
)
def get_student_history(
    student_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    x_student_id: Annotated[str | None, Header(alias="X-Student-Id")] = None,
) -> list[TestAttemptSummary]:
    """Retrieve immutable history of completed test attempts for a student."""
    verify_student_authorization(student_id, x_student_id)
    attempts = (
        db.execute(
            select(StudentTestAttempt)
            .where(StudentTestAttempt.student_id == student_id)
            .order_by(desc(StudentTestAttempt.submitted_at))
            .limit(limit)
        )
        .scalars()
        .all()
    )

    return [
        TestAttemptSummary(
            attempt_id=a.attempt_id,
            test_id=a.test_id,
            student_id=a.student_id,
            blueprint_id=a.blueprint_id,
            subject=a.subject,
            chapter=a.chapter,
            started_at=a.started_at,
            submitted_at=a.submitted_at,
            total_questions=a.total_questions,
            attempted_count=a.attempted_count,
            correct_count=a.correct_count,
            incorrect_count=a.incorrect_count,
            unanswered_count=a.unanswered_count,
            score=a.score,
            max_score=a.max_score,
            accuracy_percent=a.accuracy_percent,
            total_time_spent_seconds=a.total_time_spent_seconds,
            time_pressure_accuracy_percent=a.time_pressure_accuracy_percent,
            guesswork_count=a.guesswork_count,
            already_submitted=True,
        )
        for a in attempts
    ]


@router.post(
    "/{student_id}/telemetry",
    response_model=TestAttemptSummary,
    summary="Record external test attempt telemetry idempotently",
)
def record_student_telemetry(
    student_id: str,
    payload: TestTelemetrySubmissionInput,
    db: Session = Depends(get_db),
    x_student_id: Annotated[str | None, Header(alias="X-Student-Id")] = None,
) -> TestAttemptSummary:
    """Directly ingest evaluated or un-evaluated question attempt telemetry for a student."""
    if payload.student_id != student_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Mismatch: URL student_id '{student_id}' does not match body student_id '{payload.student_id}'.",
        )
    verify_student_authorization(student_id, x_student_id)

    # Resolve questions and options from DB to check correctness and stems
    q_ids = [q.question_id for q in payload.questions]
    db_questions = (
        db.execute(select(Question).where(Question.question_id.in_(q_ids)))
        .scalars()
        .all()
    )
    db_q_map = {q.question_id: q for q in db_questions}
    db_options = (
        db.execute(select(QuestionOption).where(QuestionOption.question_id.in_(q_ids)))
        .scalars()
        .all()
    )
    options_by_q: dict[uuid.UUID, list[QuestionOption]] = {}
    for opt in db_options:
        options_by_q.setdefault(opt.question_id, []).append(opt)

    eval_questions = []
    for q_input in payload.questions:
        db_q = db_q_map.get(q_input.question_id)
        stem = db_q.stem_markdown if db_q else ""
        q_type = db_q.question_type if db_q else "mcq_single"

        # Determine correctness if final answer given
        # In standalone telemetry, if answer equals first correct option
        is_corr = False
        corr_ans = ""
        if db_q:
            # Check options
            corr_opts = [o.option_label for o in options_by_q.get(q_input.question_id, []) if o.is_correct]
            if corr_opts:
                corr_ans = corr_opts[0]
                if q_input.final_submitted_answer and q_input.final_submitted_answer.strip().upper() == corr_ans.strip().upper():
                    is_corr = True

        eval_questions.append(
            {
                "question_id": q_input.question_id,
                "question_type": q_type,
                "subject": payload.subject,
                "chapter": payload.chapter,
                "concept_name": payload.chapter or payload.subject,
                "stem_markdown": stem,
                "is_correct": is_corr,
                "is_skipped": q_input.is_skipped,
                "student_response": q_input.final_submitted_answer,
                "correct_answer": corr_ans,
                "time_spent_seconds": q_input.time_spent_seconds,
                "first_selected_answer": q_input.first_selected_answer,
                "final_submitted_answer": q_input.final_submitted_answer,
                "answer_change_count": q_input.answer_change_count,
                "marked_for_review": q_input.marked_for_review,
                "answered_after_review": q_input.answered_after_review,
                "opened_at": q_input.opened_at,
                "first_answered_at": q_input.first_answered_at,
                "last_changed_at": q_input.last_changed_at,
                "positive_marks": 4.0,
                "negative_marks": 1.0,
                "marks_awarded": 4.0 if is_corr else (-1.0 if not q_input.is_skipped else 0.0),
            }
        )

    attempt, already_submitted = _telemetry_service.record_test_submission(
        db=db,
        student_id=student_id,
        test_id=payload.test_id,
        subject=payload.subject,
        chapter=payload.chapter,
        blueprint_id=payload.blueprint_id,
        started_at=payload.started_at,
        submitted_at=payload.submitted_at,
        total_duration_seconds=payload.total_duration_seconds,
        time_limit_seconds=payload.time_limit_seconds,
        evaluated_questions=eval_questions,
    )

    return TestAttemptSummary(
        attempt_id=attempt.attempt_id,
        test_id=attempt.test_id,
        student_id=attempt.student_id,
        blueprint_id=attempt.blueprint_id,
        subject=attempt.subject,
        chapter=attempt.chapter,
        started_at=attempt.started_at,
        submitted_at=attempt.submitted_at,
        total_questions=attempt.total_questions,
        attempted_count=attempt.attempted_count,
        correct_count=attempt.correct_count,
        incorrect_count=attempt.incorrect_count,
        unanswered_count=attempt.unanswered_count,
        score=attempt.score,
        max_score=attempt.max_score,
        accuracy_percent=attempt.accuracy_percent,
        total_time_spent_seconds=attempt.total_time_spent_seconds,
        time_pressure_accuracy_percent=attempt.time_pressure_accuracy_percent,
        guesswork_count=attempt.guesswork_count,
        already_submitted=already_submitted,
    )
