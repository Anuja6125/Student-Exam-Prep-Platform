"""Structured Pydantic schemas for the Independent Critic/Solver Agent."""

from typing import Literal

from pydantic import BaseModel, Field

# Supported outcomes: verified (all passed), needs_review (ambiguous/uncertain/mismatch), rejected (malformed/unusable)
CriticVerificationStatus = Literal[
    "verified",
    "needs_review",
    "rejected",
    "answer_mismatch",
    "ambiguous",
    "incomplete",
    "requires_human_review",
    "unavailable",
    "error",
]


class IndependentSolveOutput(BaseModel):
    """Structured blind-solve output produced by the Critic without seeing the answer key."""

    solvable: bool = Field(..., description="Whether the question contains enough information to solve.")
    missing_context_or_diagram: bool = Field(
        default=False,
        description="True if a required diagram, table, or passage is missing.",
    )
    is_ambiguous: bool = Field(
        default=False,
        description="True if multiple answers are valid or wording is ambiguous.",
    )
    options_plausible_and_distinct: bool = Field(
        default=True,
        description="False if MCQ options are duplicate, implausible, or malformed.",
    )
    independent_answer: str | None = Field(
        default=None,
        description="Independently derived answer (e.g., 'A', 'A,C', or '8').",
    )
    independent_numeric_value: float | None = Field(
        default=None,
        description="Numeric value if the question is mathematical/numerical.",
    )
    python_check_expression: str | None = Field(
        default=None,
        description="Optional pure arithmetic expression for deterministic Python verification.",
    )
    reasoning_summary: str = Field(..., min_length=1)
    identified_issues: list[str] = Field(default_factory=list)
    confidence_score: float = Field(..., ge=0.0, le=1.0)


class CriticVerificationResult(BaseModel):
    """Final independent verification report for a single transformed question."""

    question_id: str
    independent_answer: str | None = None
    extracted_answer: str | None = None
    answers_match: bool | None = None
    deterministic_math_check_passed: bool | None = None
    verification_status: CriticVerificationStatus
    normalized_status: Literal["verified", "needs_review", "rejected"] = "needs_review"
    reasoning_summary: str
    identified_issues: list[str] = Field(default_factory=list)
    confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)
    requires_human_review: bool = True
    attempts: int = 1
    agent_available: bool = True
