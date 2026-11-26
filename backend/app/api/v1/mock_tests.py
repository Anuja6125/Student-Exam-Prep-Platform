"""Mock Test Engine API v1 endpoints (`/api/v1/mock-tests`)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.mock_test import (
    MockTestAvailabilityResponse,
    MockTestGenerateRequest,
    MockTestResultResponse,
    MockTestSessionResponse,
    MockTestSubmitRequest,
)
from app.services.mock_test_service import MockTestError, MockTestService

router = APIRouter(prefix="/mock-tests", tags=["Mock Tests"])
_service = MockTestService()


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
def get_mock_test(test_id: uuid.UUID) -> MockTestSessionResponse:
    """Retrieve generated mock test questions without exposing answers or explanations."""
    try:
        return _service.get_test(test_id)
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
) -> MockTestResultResponse:
    """Grade student responses idempotently and return score and question-wise feedback."""
    try:
        return _service.submit_test(test_id, payload)
    except MockTestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get(
    "/{test_id}/results",
    response_model=MockTestResultResponse,
    summary="Retrieve mock test score and feedback after submission",
)
def get_mock_test_results(test_id: uuid.UUID) -> MockTestResultResponse:
    """Return score, correct answers, and explanations only after submission."""
    try:
        return _service.get_results(test_id)
    except MockTestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
