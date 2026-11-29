"""5-Year Trend & Pattern Intelligence Engine powered by `pyqs.analysis` and SEPP database records."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
import uuid

from pyqs import analysis as pyqs_analysis
from pyqs.errors import NoDataError
from pyqs.models import Paper, Question
from sqlalchemy.orm import Session

from app.schemas.analytics import (
    ArchetypeItem,
    DataQualitySafeguardsSchema,
    DifficultyItem,
    HighYieldIntelligenceReportSchema,
    HighYieldTopicItem,
    RollingWindowBounds,
    SubjectDistributionItem,
    TopicRecurrenceItem,
    TrendAnalysisReport,
    YearlyTrendSection,
    YoYTopicChangeItem,
)
from app.services.archetype_classifier import analyze_question_archetypes
from app.services.pyqs_adapter import SEPPTopyqsAdapter
from app.services.trend_intelligence import (
    audit_data_quality_safeguards,
    compute_difficulty_distribution,
    compute_high_yield_intelligence,
    compute_recurrence_intervals,
    compute_yoy_changes,
)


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
        start_year: int | None = None,
        end_year: int | None = None,
        only_verified: bool = True,
        filters: pyqs_analysis.Filters | None = None,
    ) -> TrendAnalysisReport:
        """Load papers via SEPPTopyqsAdapter and compute structured Phase 2 trend analytics."""
        effective_window_size = (
            max(1, window_years) if window_years is not None else self.default_window_years
        )

        # Audit database question status counts for coverage reporting
        status_counts = self.adapter.count_questions_by_status(
            session=session,
            exam_code=exam_code,
            years=years,
        )
        verified_count = status_counts.get("verified", 0)
        auto_val_count = status_counts.get("auto_validated", 0)
        unverified_count = status_counts.get("unverified", 0)
        held_out_count = (auto_val_count + unverified_count) if only_verified else 0

        # Load papers from DB (filtering to verified-only when only_verified=True)
        all_papers = self.adapter.load_papers(
            session=session,
            exam_code=exam_code,
            years=years,
            paper_ids=paper_ids,
            only_verified=only_verified,
        )

        if subject and subject.strip():
            all_papers = _filter_papers_by_subject(all_papers, subject)

        # Window calculation
        discovered_years = sorted({p.year for p in all_papers if p.year is not None})
        if start_year is not None and end_year is not None:
            eff_start = start_year
            eff_end = end_year
            papers = [
                p
                for p in all_papers
                if p.year is None or (eff_start <= p.year <= eff_end)
            ]
        elif discovered_years or reference_year is not None:
            eff_end = reference_year if reference_year is not None else max(discovered_years)
            eff_start = eff_end - effective_window_size + 1
            papers = [
                p
                for p in all_papers
                if p.year is None or (eff_start <= p.year <= eff_end)
            ]
        else:
            eff_start = None
            eff_end = None
            papers = list(all_papers)

        window_years_found = sorted({p.year for p in papers if p.year is not None})
        rolling_window = RollingWindowBounds(
            window_size_years=effective_window_size,
            start_year=eff_start,
            end_year=eff_end,
            available_years_in_window=window_years_found,
        )

        # Audit data quality safeguards
        safeguards = audit_data_quality_safeguards(
            is_critic_verified_only=only_verified,
            total_verified_questions=sum(len(p.questions) for p in papers) if only_verified else verified_count,
            total_unverified_questions=held_out_count,
            available_years=window_years_found,
            start_year=eff_start,
            end_year=eff_end,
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
                data_quality_safeguards=DataQualitySafeguardsSchema(
                    is_critic_verified_only=safeguards.is_critic_verified_only,
                    total_verified_questions_evaluated=safeguards.total_verified_questions_evaluated,
                    total_unverified_questions_held_out=safeguards.total_unverified_questions_held_out,
                    sample_size_assessment=safeguards.sample_size_assessment,
                    available_years_found=safeguards.available_years_found,
                    expected_window_years=safeguards.expected_window_years,
                    missing_years=safeguards.missing_years,
                    coverage_warnings=safeguards.coverage_warnings,
                ),
                warnings=["No matching examination papers or questions found."] + safeguards.coverage_warnings,
            )

        warnings: list[str] = list(safeguards.coverage_warnings)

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
                f"rolling window ({eff_start}–{eff_end})."
            )
            warnings.append(reason_msg)
            yearly_trends = YearlyTrendSection(
                available=False,
                distinct_years_found=window_years_found,
                reason=reason_msg,
                report=None,
            )
            overall_status = "partial_single_year"

        # 8. Phase 2: Archetype Clustering
        archetypes = analyze_question_archetypes(selected_questions)
        archetype_items = [
            ArchetypeItem(
                archetype=a.archetype,
                display_name=a.display_name,
                total_questions=a.total_questions,
                question_share=a.question_share,
                total_marks=a.total_marks,
                marks_share=a.marks_share,
                yearly_counts=a.yearly_counts,
                trend_direction=a.trend_direction,
            )
            for a in archetypes
        ]

        # 9. Phase 2: Topic Recurrence Intervals & Streaks
        recurrence_stats = compute_recurrence_intervals(papers, window_years_found)
        recurrence_items = [
            TopicRecurrenceItem(
                topic=r.topic,
                subject=r.subject,
                total_questions=r.total_questions,
                total_marks=r.total_marks,
                question_share=r.question_share,
                marks_share=r.marks_share,
                years_active=r.years_active,
                recurrence_rate=r.recurrence_rate,
                avg_interval_years=r.avg_interval_years,
                max_gap_years=r.max_gap_years,
                current_streak_years=r.current_streak_years,
                yearly_counts=r.yearly_counts,
            )
            for r in recurrence_stats
        ]

        # 10. Phase 2: Year-over-Year Topic Trajectories
        yoy_changes = compute_yoy_changes(recurrence_stats, window_years_found)
        yoy_items = [
            YoYTopicChangeItem(
                topic=c.topic,
                from_year=c.from_year,
                to_year=c.to_year,
                from_count=c.from_count,
                to_count=c.to_count,
                delta=c.delta,
                pct_change=c.pct_change,
                trajectory=c.trajectory,
            )
            for c in yoy_changes
        ]

        # 11. Phase 2: Difficulty Distribution
        diff_dist = compute_difficulty_distribution(selected_questions)
        diff_items = [
            DifficultyItem(
                difficulty=d.difficulty,
                questions=d.questions,
                question_share=d.question_share,
                marks=d.marks,
                marks_share=d.marks_share,
                yearly_counts=d.yearly_counts,
            )
            for d in diff_dist
        ]

        # 12. Phase 2: High-Yield Intelligence
        high_yield_report = compute_high_yield_intelligence(
            recurrence_stats, yoy_changes, window_years_found
        )
        high_yield_schema = HighYieldIntelligenceReportSchema(
            is_prediction=high_yield_report.is_prediction,
            disclaimer=high_yield_report.disclaimer,
            total_topics_evaluated=high_yield_report.total_topics_evaluated,
            tier_1_count=high_yield_report.tier_1_count,
            tier_2_count=high_yield_report.tier_2_count,
            tier_3_count=high_yield_report.tier_3_count,
            ranked_topics=[
                HighYieldTopicItem(
                    rank=t.rank,
                    topic=t.topic,
                    subject=t.subject,
                    high_yield_score=t.high_yield_score,
                    yield_tier=t.yield_tier,
                    recurrence_rate=t.recurrence_rate,
                    total_questions=t.total_questions,
                    question_share=t.question_share,
                    total_marks=t.total_marks,
                    marks_share=t.marks_share,
                    momentum=t.momentum,
                    recommended_focus=t.recommended_focus,
                )
                for t in high_yield_report.ranked_topics
            ],
            held_out_validation_correlation=high_yield_report.held_out_validation_correlation,
            validation_note=high_yield_report.validation_note,
        )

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
            archetype_distribution=archetype_items,
            topic_recurrence=recurrence_items,
            yoy_topic_changes=yoy_items,
            difficulty_distribution=diff_items,
            high_yield_intelligence=high_yield_schema,
            data_quality_safeguards=DataQualitySafeguardsSchema(
                is_critic_verified_only=safeguards.is_critic_verified_only,
                total_verified_questions_evaluated=safeguards.total_verified_questions_evaluated,
                total_unverified_questions_held_out=safeguards.total_unverified_questions_held_out,
                sample_size_assessment=safeguards.sample_size_assessment,
                available_years_found=safeguards.available_years_found,
                expected_window_years=safeguards.expected_window_years,
                missing_years=safeguards.missing_years,
                coverage_warnings=safeguards.coverage_warnings,
            ),
            warnings=warnings,
        )
