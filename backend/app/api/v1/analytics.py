"""Analytics API v1 endpoints powered by TrendAnalysisService and Supabase records."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.analytics import (
    AnalyticsOverviewResponse,
    ChaptersDistributionResponse,
    HistoricalTrendsResponse,
    MicroConceptsDistributionResponse,
    SubjectsDistributionResponse,
)
from app.services.analytics_service import AnalyticsDashboardService

router = APIRouter(prefix="/analytics", tags=["Analytics"])
_service = AnalyticsDashboardService()


@router.get("/overview", response_model=AnalyticsOverviewResponse, summary="Analytics overview")
def get_analytics_overview(
    exam_code: str | None = Query(default=None, description="Optional exam code filter"),
    window_years: int = Query(default=5, ge=1, le=20, description="Rolling window in years"),
    db: Session = Depends(get_db),
) -> AnalyticsOverviewResponse:
    """Return total ingested papers, questions, subjects, chapters, and micro-concepts."""
    return _service.get_overview(db, exam_code=exam_code, window_years=window_years)


@router.get("/subjects", response_model=SubjectsDistributionResponse, summary="Subject distribution")
def get_subject_distribution(
    exam_code: str | None = Query(default=None, description="Optional exam code filter"),
    db: Session = Depends(get_db),
) -> SubjectsDistributionResponse:
    """Return question distribution grouped by subject."""
    return _service.get_subjects(db, exam_code=exam_code)


@router.get("/chapters", response_model=ChaptersDistributionResponse, summary="Chapter distribution")
def get_chapter_distribution(
    subject: str | None = Query(default=None, description="Filter chapters by subject name"),
    exam_code: str | None = Query(default=None, description="Optional exam code filter"),
    db: Session = Depends(get_db),
) -> ChaptersDistributionResponse:
    """Return chapter-wise question distribution filtered optionally by subject."""
    return _service.get_chapters(db, subject=subject, exam_code=exam_code)


@router.get("/concepts", response_model=MicroConceptsDistributionResponse, summary="Micro-concept distribution")
def get_concept_distribution(
    chapter: str | None = Query(default=None, description="Filter micro-concepts by chapter name"),
    subject: str | None = Query(default=None, description="Optional subject filter"),
    exam_code: str | None = Query(default=None, description="Optional exam code filter"),
    db: Session = Depends(get_db),
) -> MicroConceptsDistributionResponse:
    """Return micro-concept distribution filtered optionally by chapter and/or subject."""
    return _service.get_concepts(db, chapter=chapter, subject=subject, exam_code=exam_code)


@router.get("/trends", response_model=HistoricalTrendsResponse, summary="Year-wise historical trends")
def get_historical_trends(
    subject: str | None = Query(default=None, description="Optional subject filter"),
    exam_code: str | None = Query(default=None, description="Optional exam code filter"),
    window_years: int = Query(default=5, ge=1, le=20, description="Rolling window in years"),
    start_year: int | None = Query(default=None, description="Optional start year for custom window"),
    end_year: int | None = Query(default=None, description="Optional end year for custom window"),
    only_verified: bool = Query(default=True, description="Enforce Critic-verified questions only"),
    db: Session = Depends(get_db),
) -> HistoricalTrendsResponse:
    """Return multi-year topic trends, archetypes, and high-yield intelligence."""
    return _service.get_trends(
        db,
        subject=subject,
        exam_code=exam_code,
        window_years=window_years,
        start_year=start_year,
        end_year=end_year,
        only_verified=only_verified,
    )


@router.get("/trends/archetypes", summary="Question archetype distribution")
def get_archetype_trends(
    subject: str | None = Query(default=None, description="Optional subject filter"),
    exam_code: str | None = Query(default=None, description="Optional exam code filter"),
    window_years: int = Query(default=5, ge=1, le=20, description="Rolling window in years"),
    only_verified: bool = Query(default=True, description="Enforce Critic-verified questions only"),
    db: Session = Depends(get_db),
):
    """Return recurring MCQ archetype distribution (numerical, assertion-reason, match, etc.)."""
    trends = _service.get_trends(
        db,
        subject=subject,
        exam_code=exam_code,
        window_years=window_years,
        only_verified=only_verified,
    )
    return {
        "status": trends.status,
        "exam_code": trends.exam_code,
        "subject": trends.subject,
        "archetype_distribution": trends.archetype_distribution,
        "data_quality_safeguards": trends.data_quality_safeguards,
    }


@router.get("/trends/high-yield", summary="Ranked high-yield topic intelligence")
def get_high_yield_topics(
    subject: str | None = Query(default=None, description="Optional subject filter"),
    exam_code: str | None = Query(default=None, description="Optional exam code filter"),
    window_years: int = Query(default=5, ge=1, le=20, description="Rolling window in years"),
    only_verified: bool = Query(default=True, description="Enforce Critic-verified questions only"),
    db: Session = Depends(get_db),
):
    """Return ranked high-yield topics with composite score, tiers, and non-predictive disclaimers."""
    trends = _service.get_trends(
        db,
        subject=subject,
        exam_code=exam_code,
        window_years=window_years,
        only_verified=only_verified,
    )
    return {
        "status": trends.status,
        "exam_code": trends.exam_code,
        "subject": trends.subject,
        "high_yield_intelligence": trends.high_yield_intelligence,
        "data_quality_safeguards": trends.data_quality_safeguards,
    }
