"""Structured Pydantic schemas for the AI Ingestion Agent and Orchestrator."""

from typing import Literal

from pydantic import BaseModel, Field

from app.ingestion.dispatcher.schemas import DispatchedResourceResult

PermittedReprocessingAction = Literal[
    "accept",
    "ocr_flagged_pages",
    "ocr_all_pages",
    "ocr_with_language",
    "flag_for_human_review",
]

PERMITTED_ACTIONS: frozenset[str] = frozenset(
    {
        "accept",
        "ocr_flagged_pages",
        "ocr_all_pages",
        "ocr_with_language",
        "flag_for_human_review",
    }
)


class AgentRecommendation(BaseModel):
    """Validated structured assessment returned by the AI Ingestion Agent."""

    is_complete: bool = Field(
        ..., description="Whether the extracted content appears sufficiently complete."
    )
    quality_assessment: str = Field(
        ..., description="Concise summary of extraction completeness and quality."
    )
    recommended_action: PermittedReprocessingAction = Field(
        ..., description="Permitted deterministic next step."
    )
    target_pages: list[int] = Field(
        default_factory=list,
        description="1-indexed page numbers to reprocess if applicable.",
    )
    target_language: str | None = Field(
        default=None,
        description="Target OCR language code (e.g., en, hi, mr) when recommending ocr_with_language.",
    )
    unresolved_issues: list[str] = Field(
        default_factory=list,
        description="Any extraction issues that could not be automatically resolved.",
    )


class IngestionOrchestrationResult(BaseModel):
    """End-to-end result of deterministic dispatch plus optional bounded AI assessment."""

    initial_result: DispatchedResourceResult
    final_result: DispatchedResourceResult
    agent_used: bool = False
    agent_available: bool = False
    attempts: int = 1
    max_retries: int = 2
    assessments: list[AgentRecommendation] = Field(default_factory=list)
    unresolved_issues: list[str] = Field(default_factory=list)
    status: Literal["success", "partial", "needs_review", "unsupported", "invalid", "error"]
