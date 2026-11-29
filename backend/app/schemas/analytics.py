"""Pydantic response schemas for the SEPP 5-Year Trend & Pattern Intelligence Engine."""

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


# --- Phase 2 Schemas ---


class ArchetypeItem(BaseModel):
    """Canonical question archetype frequency and distribution metrics."""

    archetype: str
    display_name: str
    total_questions: int = 0
    question_share: float = 0.0
    total_marks: float = 0.0
    marks_share: float = 0.0
    yearly_counts: dict[int, int] = Field(default_factory=dict)
    trend_direction: str = "stable"


class TopicRecurrenceItem(BaseModel):
    """Topic recurrence intervals and streak analysis."""

    topic: str
    subject: str
    total_questions: int = 0
    total_marks: float = 0.0
    question_share: float = 0.0
    marks_share: float = 0.0
    years_active: list[int] = Field(default_factory=list)
    recurrence_rate: float = 0.0
    avg_interval_years: float = 1.0
    max_gap_years: int = 0
    current_streak_years: int = 0
    yearly_counts: dict[int, int] = Field(default_factory=dict)


class YoYTopicChangeItem(BaseModel):
    """Year-over-Year frequency change and trajectory for a topic."""

    topic: str
    from_year: int
    to_year: int
    from_count: int
    to_count: int
    delta: int
    pct_change: float | None = None
    trajectory: str  # "rising", "falling", "stable", "new_entry", "dormant"


class DifficultyItem(BaseModel):
    """Difficulty distribution statistics."""

    difficulty: str
    questions: int = 0
    question_share: float = 0.0
    marks: float = 0.0
    marks_share: float = 0.0
    yearly_counts: dict[int, int] = Field(default_factory=dict)


class HighYieldTopicItem(BaseModel):
    """Ranked high-yield topic intelligence."""

    rank: int
    topic: str
    subject: str
    high_yield_score: float  # 0 to 100
    yield_tier: str  # "Tier 1: High Yield (Core Focus)", "Tier 2: Moderate Yield", "Tier 3: Low Yield"
    recurrence_rate: float
    total_questions: int
    question_share: float
    total_marks: float
    marks_share: float
    momentum: str
    recommended_focus: str


class HighYieldIntelligenceReportSchema(BaseModel):
    """High-yield topic ranking report with explicit non-predictive disclaimers."""

    is_prediction: bool = False
    disclaimer: str
    total_topics_evaluated: int = 0
    tier_1_count: int = 0
    tier_2_count: int = 0
    tier_3_count: int = 0
    ranked_topics: list[HighYieldTopicItem] = Field(default_factory=list)
    held_out_validation_correlation: float | None = None
    validation_note: str | None = None


class DataQualitySafeguardsSchema(BaseModel):
    """Data quality and historical coverage audit findings."""

    is_critic_verified_only: bool = True
    total_verified_questions_evaluated: int = 0
    total_unverified_questions_held_out: int = 0
    sample_size_assessment: str = "insufficient"
    available_years_found: list[int] = Field(default_factory=list)
    expected_window_years: list[int] = Field(default_factory=list)
    missing_years: list[int] = Field(default_factory=list)
    coverage_warnings: list[str] = Field(default_factory=list)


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
    archetype_distribution: list[ArchetypeItem] = Field(default_factory=list)
    topic_recurrence: list[TopicRecurrenceItem] = Field(default_factory=list)
    yoy_topic_changes: list[YoYTopicChangeItem] = Field(default_factory=list)
    difficulty_distribution: list[DifficultyItem] = Field(default_factory=list)
    high_yield_intelligence: HighYieldIntelligenceReportSchema | None = None
    data_quality_safeguards: DataQualitySafeguardsSchema | None = None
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
    archetype_distribution: list[ArchetypeItem] = Field(default_factory=list)
    topic_recurrence: list[TopicRecurrenceItem] = Field(default_factory=list)
    yoy_topic_changes: list[YoYTopicChangeItem] = Field(default_factory=list)
    difficulty_distribution: list[DifficultyItem] = Field(default_factory=list)
    high_yield_intelligence: HighYieldIntelligenceReportSchema | None = None
    data_quality_safeguards: DataQualitySafeguardsSchema | None = None
