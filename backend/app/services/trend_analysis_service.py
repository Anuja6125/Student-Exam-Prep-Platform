"""MVP Trend Analysis Engine powered by `pyqs.analysis` and `SEPPTopyqsAdapter`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
import uuid

from pyqs import analysis as pyqs_analysis
from pyqs.errors import NoDataError
from pyqs.models import Paper, Question
from sqlalchemy.orm import Session

from app.schemas.analytics import (
    RollingWindowBounds,
    SubjectDistributionItem,
    TrendAnalysisReport,
    YearlyTrendSection,
)
from app.services.pyqs_adapter import SEPPTopyqsAdapter


def _compute_subject_distribution(papers: Sequence[Paper]) -> list[SubjectDistributionItem]:
    """Aggregate question counts, marks, shares, and paper counts per subject."""
    buckets: dict[str, list[Question]] = {}
    for paper in papers:
        for q in paper.questions:
            subj = (q.extra.get("subject") if q.extra else None) or paper.subject or "Unspecified"
            buckets.setdefault(subj, []).append(q)

    total_q = sum(len(items) for items in buckets.values())
    total_m = float(sum(q.effective_marks for items in buckets.values() for q in items))

    rows: list[SubjectDistributionItem] = []
    for subj, items in buckets.items():
        q_count = len(items)
        m_sum = float(sum(q.effective_marks for q in items))
        p_count = len({q.paper_key for q in items})
        rows.append(
            SubjectDistributionItem(
                subject=subj,
                questions=q_count,
                marks=m_sum,
                question_share=round(q_count / total_q, 4) if total_q else 0.0,
                marks_share=round(m_sum / total_m, 4) if total_m else 0.0,
                papers=p_count,
            )
        )
    rows.sort(key=lambda r: (-r.questions, -r.marks, r.subject.casefold()))
    return rows


def _filter_papers_by_subject(papers: Sequence[Paper], subject: str) -> list[Paper]:
    """Return shallow copies of Papers containing only questions matching `subject`."""
    target = subject.strip().casefold()
    filtered: list[Paper] = []
    for p in papers:
        matching_qs = [
            q
            for q in p.questions
            if ((q.extra.get("subject") if q.extra else None) or p.subject or "").strip().casefold()
            == target
        ]
        if not matching_qs:
            continue
        new_p = Paper(
            path=p.path,
            exam=p.exam,
            year=p.year,
            subject=p.subject,
            board=p.board,
            title=p.title,
            latex=p.latex,
            schema_version=p.schema_version,
            warnings=list(p.warnings),
        )
        new_p.extend(matching_qs)
        filtered.append(new_p)
    return filtered


class TrendAnalysisService:
    """Computes chapter, concept, type, marks, and multi-year trend analytics via `pyqs`."""

    def __init__(
        self,
        adapter: SEPPTopyqsAdapter | None = None,
        default_window_years: int = 5,
    ) -> None:
        self.adapter = adapter or SEPPTopyqsAdapter()
        self.default_window_years = max(1, default_window_years)

    def analyze(
        self,
        session: Session,
        exam_code: str | None = None,
        subject: str | None = None,
        years: Sequence[int] | None = None,
        paper_ids: Sequence[uuid.UUID | str] | None = None,
        window_years: int | None = None,
        reference_year: int | None = None,
        filters: pyqs_analysis.Filters | None = None,
    ) -> TrendAnalysisReport:
        """Load papers via SEPPTopyqsAdapter and compute structured `pyqs` analytics."""
        effective_window_size = (
            max(1, window_years) if window_years is not None else self.default_window_years
        )

        all_papers = self.adapter.load_papers(
            session=session,
            exam_code=exam_code,
            years=years,
            paper_ids=paper_ids,
        )

        if subject and subject.strip():
            all_papers = _filter_papers_by_subject(all_papers, subject)

        # Dynamic rolling window calculation (not hardcoded to a static year range)
        discovered_years = sorted({p.year for p in all_papers if p.year is not None})
        if discovered_years or reference_year is not None:
            end_year = reference_year if reference_year is not None else max(discovered_years)
            start_year = end_year - effective_window_size + 1
            papers = [
                p
                for p in all_papers
                if p.year is None or (start_year <= p.year <= end_year)
            ]
        else:
            start_year = None
            end_year = None
            papers = list(all_papers)

        window_years_found = sorted({p.year for p in papers if p.year is not None})
        rolling_window = RollingWindowBounds(
            window_size_years=effective_window_size,
            start_year=start_year,
            end_year=end_year,
            available_years_in_window=window_years_found,
        )

        selected_questions = pyqs_analysis.select_questions(papers, filters)
        if not papers or not selected_questions:
            return TrendAnalysisReport(
                status="empty",
                exam_code_filter=exam_code,
                subject_filter=subject,
                rolling_window=rolling_window,
                yearly_topic_trends=YearlyTrendSection(
                    available=False,
                    distinct_years_found=window_years_found,
                    reason="No papers or questions matched the requested filters.",
                ),
                warnings=["No matching examination papers or questions found."],
            )

        warnings: list[str] = []

        # 1. Headline Summary (`pyqs.analysis.summarise`)
        summary_report = pyqs_analysis.summarise(papers, selected_questions)

        # 2. Subject-wise distribution
        subject_dist = _compute_subject_distribution(papers)

        # 3. Chapter-wise frequency (`pyqs.analysis.topic_stats`)
        topic_report = pyqs_analysis.topic_stats(papers, filters=filters)

        # 4. Micro-concept frequency (`pyqs.analysis.concept_stats`)
        concept_dict: dict[str, Any] | None = None
        try:
            concept_report = pyqs_analysis.concept_stats(papers, filters=filters)
            concept_dict = concept_report.to_dict()
        except NoDataError as exc:
            warnings.append(f"Micro-concept stats unavailable: {exc}")

        # 5. Question-type distribution (`pyqs.analysis.type_stats`)
        type_report = pyqs_analysis.type_stats(papers, filters=filters)

        # 6. Marks distribution (`pyqs.analysis.marks_distribution`)
        marks_report = pyqs_analysis.marks_distribution(papers, filters=filters)

        # 7. Year-wise topic trends (`pyqs.analysis.trend`) — requires >= 2 distinct years
        try:
            trend_report = pyqs_analysis.trend(papers, filters=filters)
            yearly_trends = YearlyTrendSection(
                available=True,
                distinct_years_found=window_years_found,
                reason=None,
                report=trend_report.to_dict(),
            )
            overall_status = "success"
        except NoDataError as exc:
            reason_msg = (
                f"Insufficient historical data for year-wise trend analysis: {exc}. "
                f"At least 2 distinct years are required within the {effective_window_size}-year "
                f"rolling window ({start_year}–{end_year})."
            )
            warnings.append(reason_msg)
            yearly_trends = YearlyTrendSection(
                available=False,
                distinct_years_found=window_years_found,
                reason=reason_msg,
                report=None,
            )
            overall_status = "partial_single_year"

        return TrendAnalysisReport(
            status=overall_status,
            exam_code_filter=exam_code,
            subject_filter=subject,
            rolling_window=rolling_window,
            total_papers=summary_report.papers,
            total_questions=summary_report.questions,
            total_marks=summary_report.marks,
            summary=summary_report.to_dict(),
            subject_distribution=subject_dist,
            chapter_frequency=topic_report.to_dict(),
            micro_concept_frequency=concept_dict,
            question_type_distribution=type_report.to_dict(),
            marks_distribution=marks_report.to_dict(),
            yearly_topic_trends=yearly_trends,
            warnings=warnings,
        )
