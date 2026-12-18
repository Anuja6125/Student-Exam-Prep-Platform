"""Mock Test Engine API v1 endpoints (`/api/v1/mock-tests`)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_student_id, get_db, require_admin_api_key
from app.schemas.mock_test import (
    AdaptiveQuizGenerateRequest,
    AdaptiveQuizResponse,
    BlueprintListResponse,
    MockTestAvailabilityResponse,
    MockTestGenerateBlueprintRequest,
    MockTestGenerateRequest,
    MockTestResultResponse,
    MockTestSessionResponse,
    MockTestSubmitRequest,
    SyntheticTwinGenerateRequest,
    SyntheticTwinResponse,
)
from app.services.adaptive_quiz_service import AdaptiveQuizService, StudentPerformanceTarget
from app.services.blueprint_service import list_available_blueprints
from app.services.mock_test_service import MockTestError, MockTestService
from app.services.synthetic_twin_generator import SyntheticTwinGenerator

router = APIRouter(prefix="/mock-tests", tags=["Mock Tests"])
_service = MockTestService()
_adaptive_service = AdaptiveQuizService(mock_service=_service)
_twin_generator = SyntheticTwinGenerator()


@router.get(
    "/blueprints",
    response_model=BlueprintListResponse,
    summary="List official and standardized examination blueprints",
)
def get_blueprints() -> BlueprintListResponse:
    """Enumerate authentic NTA JEE Main, NEET, and subject diagnostic blueprints."""
    blueprints = list_available_blueprints()
    return BlueprintListResponse(
        total_blueprints=len(blueprints),
        blueprints=blueprints,
    )


@router.post(
    "/generate-blueprint",
    response_model=MockTestSessionResponse,
    summary="Generate a structured mock test adhering to an exam blueprint",
)
def generate_blueprint_mock_test(
    payload: MockTestGenerateBlueprintRequest,
    db: Session = Depends(get_db),
) -> MockTestSessionResponse:
    """Generate a multi-section mock test using verified questions according to an exam blueprint."""
    try:
        return _service.generate_blueprint_test(db, payload)
    except MockTestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/synthetic-twin",
    response_model=SyntheticTwinResponse,
    summary="Generate a synthetic question variation verified by CriticSolverAgent",
    dependencies=[Depends(require_admin_api_key)],
)
def generate_synthetic_twin_question(
    payload: SyntheticTwinGenerateRequest,
) -> SyntheticTwinResponse:
    """Synthesize a new question variation with distractors, gated by independent Critic verification."""
    result = _twin_generator.generate_synthetic_twin(
        original_stem=payload.stem,
        question_type=payload.question_type,
        concept_name=payload.concept_name,
        subject=payload.subject,
        options=payload.options,
        original_answer=payload.original_answer,
        original_question_id=payload.original_question_id,
        deliberately_corrupt_answer=payload.deliberately_corrupt_answer,
    )
    conf = (
        float(result.critic_verification.confidence_score)
        if result.critic_verification and result.critic_verification.confidence_score is not None
        else None
    )
    return SyntheticTwinResponse(
        is_verified=result.is_verified,
        status=result.status,
        rejection_reason=result.rejection_reason,
        synthetic_question=result.synthetic_question,
        critic_confidence=conf,
    )


@router.post(
    "/adaptive-quiz",
    response_model=AdaptiveQuizResponse,
    summary="Generate an adaptive quiz with Knowledge Graph prerequisite remediation",
)
def generate_adaptive_quiz(
    payload: AdaptiveQuizGenerateRequest,
    db: Session = Depends(get_db),
) -> AdaptiveQuizResponse:
    """Generate an adaptive quiz targeting student weak concepts and prerequisite remediation."""
    target = StudentPerformanceTarget(
        subject=payload.subject,
        weak_concept_names=payload.weak_concept_names,
        weak_chapter_names=payload.weak_chapter_names,
        remediation_mode=payload.remediation_mode,
        question_count=payload.question_count,
    )
    try:
        session_resp, plan_dict = _adaptive_service.create_quiz_session(
            session=db,
            target=target,
            duration_minutes=payload.duration_minutes,
        )
        return AdaptiveQuizResponse(
            session=session_resp,
            adaptive_plan=plan_dict,
        )
    except MockTestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get(
    "/available",
    response_model=MockTestAvailabilityResponse,
    summary="Available subjects and eligible question counts",
)
def get_available_mock_questions(
    db: Session = Depends(get_db),
) -> MockTestAvailabilityResponse:
    """List subjects/chapters with counts of strictly verified, answer-keyed eligible questions."""
    return _service.get_availability(db)


@router.post(
    "/generate",
    response_model=MockTestSessionResponse,
    summary="Generate a mock test session from eligible questions",
)
def generate_mock_test(
    payload: MockTestGenerateRequest,
    db: Session = Depends(get_db),
) -> MockTestSessionResponse:
    """Generate a mock test filtered by subject, optional chapter, and question count."""
    try:
        return _service.generate_test(db, payload)
    except MockTestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get(
    "/{test_id}",
    response_model=MockTestSessionResponse,
    summary="Retrieve test questions without correct answers",
)
def get_mock_test(
    test_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> MockTestSessionResponse:
    """Retrieve generated mock test questions without exposing answers or explanations."""
    try:
        return _service.get_test(test_id, db=db)
    except MockTestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/{test_id}/submit",
    response_model=MockTestResultResponse,
    summary="Submit student responses and evaluate mock test",
)
def submit_mock_test(
    test_id: uuid.UUID,
    payload: MockTestSubmitRequest,
    db: Session = Depends(get_db),
    current_student_id: str = Depends(get_current_student_id),
) -> MockTestResultResponse:
    """Grade student responses idempotently and return score and question-wise feedback."""
    try:
        return _service.submit_test(
            test_id,
            payload,
            session=db,
            authenticated_student_id=current_student_id,
        )
    except MockTestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get(
    "/{test_id}/results",
    response_model=MockTestResultResponse,
    summary="Retrieve mock test score and feedback after submission",
)
def get_mock_test_results(
    test_id: uuid.UUID,
    db: Session = Depends(get_db),
    student_id: uuid.UUID = Depends(get_current_student_id),
) -> MockTestResultResponse:
    """Return score, correct answers, and explanations only after submission."""
    try:
        return _service.get_results(test_id, db=db, student_id=str(student_id))
    except MockTestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
