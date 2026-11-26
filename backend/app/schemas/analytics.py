"""Pydantic response schemas for the SEPP MVP Trend Analysis Engine."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class RollingWindowBounds(BaseModel):
    """Dynamic rolling window bounds derived from available examination years."""

    window_size_years: int = Field(..., ge=1)
    start_year: int | None = None
    end_year: int | None = None
    available_years_in_window: list[int] = Field(default_factory=list)


class SubjectDistributionItem(BaseModel):
    """Subject-wise question and marks distribution."""

    subject: str
    questions: int
    marks: float
    question_share: float
    marks_share: float
    papers: int


class YearlyTrendSection(BaseModel):
    """Wraps `pyqs.analysis.trend()` output or explains why multi-year trends are unavailable."""

    available: bool
    minimum_years_required: int = 2
    distinct_years_found: list[int] = Field(default_factory=list)
    reason: str | None = None
    report: dict[str, Any] | None = None


class TrendAnalysisReport(BaseModel):
    """Structured JSON analytics produced by TrendAnalysisService."""

    status: Literal["success", "partial_single_year", "empty"]
    exam_code_filter: str | None = None
    subject_filter: str | None = None
    rolling_window: RollingWindowBounds
    total_papers: int = 0
    total_questions: int = 0
    total_marks: float = 0.0
    summary: dict[str, Any] | None = None
    subject_distribution: list[SubjectDistributionItem] = Field(default_factory=list)
    chapter_frequency: dict[str, Any] | None = None
    micro_concept_frequency: dict[str, Any] | None = None
    question_type_distribution: dict[str, Any] | None = None
    marks_distribution: dict[str, Any] | None = None
    yearly_topic_trends: YearlyTrendSection
    warnings: list[str] = Field(default_factory=list)


class AnalyticsOverviewResponse(BaseModel):
    """Headline counts and historical trend readiness for the overview dashboard."""

    status: Literal["success", "partial_single_year", "empty"]
    total_papers: int = 0
    total_questions: int = 0
    total_marks: float = 0.0
    total_subjects: int = 0
    catalog_subjects: int = 0
    total_chapters: int = 0
    catalog_chapters: int = 0
    total_micro_concepts: int = 0
    catalog_micro_concepts: int = 0
    available_years: list[int] = Field(default_factory=list)
    rolling_window: RollingWindowBounds
    trends_available: bool = False
    trends_message: str | None = None


class SubjectBreakdownItem(BaseModel):
    """Subject-level distribution including active vs catalog coverage."""

    subject: str
    questions: int = 0
    marks: float = 0.0
    question_share: float = 0.0
    marks_share: float = 0.0
    papers: int = 0
    active_chapters: int = 0
    catalog_chapters: int = 0
    active_micro_concepts: int = 0


class SubjectsDistributionResponse(BaseModel):
    """Response payload for GET /api/v1/analytics/subjects."""

    status: Literal["success", "partial_single_year", "empty"]
    total_questions: int = 0
    total_marks: float = 0.0
    subjects: list[SubjectBreakdownItem] = Field(default_factory=list)


class ChapterDistributionItem(BaseModel):
    """Chapter-wise distribution derived from pyqs.analysis.topic_stats."""

    chapter: str
    subject: str | None = None
    questions: int = 0
    marks: float = 0.0
    question_share: float = 0.0
    marks_share: float = 0.0
    papers: int = 0
    micro_concepts_count: int = 0
    question_types: dict[str, int] = Field(default_factory=dict)


class ChaptersDistributionResponse(BaseModel):
    """Response payload for GET /api/v1/analytics/chapters."""

    status: Literal["success", "partial_single_year", "empty"]
    subject: str | None = None
    total_questions: int = 0
    total_marks: float = 0.0
    total_papers: int = 0
    catalog_chapters_count: int = 0
    chapters: list[ChapterDistributionItem] = Field(default_factory=list)


class MicroConceptDistributionItem(BaseModel):
    """Micro-concept frequency mapped from database concept associations."""

    micro_concept: str
    chapter: str | None = None
    subject: str | None = None
    questions: int = 0
    question_share: float = 0.0
    years: list[int] = Field(default_factory=list)


class MicroConceptsDistributionResponse(BaseModel):
    """Response payload for GET /api/v1/analytics/concepts."""

    status: Literal["success", "partial_single_year", "empty"]
    subject: str | None = None
    chapter: str | None = None
    total_questions: int = 0
    total_concepts: int = 0
    concepts: list[MicroConceptDistributionItem] = Field(default_factory=list)


class HistoricalTrendsResponse(BaseModel):
    """Response payload for GET /api/v1/analytics/trends."""

    status: Literal["success", "partial_single_year", "empty"]
    exam_code: str | None = None
    subject: str | None = None
    available: bool = False
    minimum_years_required: int = 2
    distinct_years_found: list[int] = Field(default_factory=list)
    rolling_window: RollingWindowBounds
    reason: str | None = None
    trends: dict[str, Any] | None = None
