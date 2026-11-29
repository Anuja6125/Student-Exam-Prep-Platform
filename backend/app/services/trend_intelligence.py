"""5-Year Trend & High-Yield Pattern Intelligence Engine for SEPP Phase 2.

Implements:
1. Topic recurrence intervals, streaks, and gaps.
2. Year-over-Year (YoY) frequency deltas and trajectories.
3. Difficulty distribution across years and topics.
4. High-yield topic intelligence with strict tiering and explicit non-predictive disclaimers.
5. Data quality safeguards: verified-only enforcement, missing year detection, and sample size audits.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import math
from typing import Any

from pyqs.models import Paper, Question

from app.services.archetype_classifier import (
    ArchetypeItemStats,
    analyze_question_archetypes,
)

PREDICTION_DISCLAIMER = (
    "Historical pattern and frequency analysis only. Indian examination authorities "
    "(NTA, UPSC, CBSE) do not announce fixed chapter weightages and can change pattern anytime. "
    "Use for syllabus prioritization, not question prediction or syllabus skipping."
)


@dataclass
class TopicRecurrenceStats:
    """Recurrence interval and persistence metrics for a single topic."""

    topic: str
    subject: str
    total_questions: int
    total_marks: float
    question_share: float
    marks_share: float
    years_active: list[int]
    recurrence_rate: float
    avg_interval_years: float
    max_gap_years: int
    current_streak_years: int
    yearly_counts: dict[int, int] = field(default_factory=dict)


@dataclass
class YoYTopicChange:
    """Year-over-Year change for a topic between two consecutive years."""

    topic: str
    from_year: int
    to_year: int
    from_count: int
    to_count: int
    delta: int
    pct_change: float | None
    trajectory: str  # "rising", "falling", "stable", "new_entry", "dormant"


@dataclass
class DifficultyDistributionItem:
    """Difficulty distribution summary."""

    difficulty: str
    questions: int
    question_share: float
    marks: float
    marks_share: float
    yearly_counts: dict[int, int] = field(default_factory=dict)


@dataclass
class HighYieldTopicRanking:
    """Ranked high-yield topic with composite intelligence score and tier."""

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
    momentum: str  # "rising", "falling", "stable", "new_entry"
    recommended_focus: str


@dataclass
class HighYieldIntelligenceReport:
    """Comprehensive high-yield topic intelligence with safety disclaimers."""

    is_prediction: bool = False
    disclaimer: str = PREDICTION_DISCLAIMER
    total_topics_evaluated: int = 0
    tier_1_count: int = 0
    tier_2_count: int = 0
    tier_3_count: int = 0
    ranked_topics: list[HighYieldTopicRanking] = field(default_factory=list)
    held_out_validation_correlation: float | None = None
    validation_note: str | None = None


@dataclass
class DataQualitySafeguards:
    """Data quality and historical coverage audit findings."""

    is_critic_verified_only: bool
    total_verified_questions_evaluated: int
    total_unverified_questions_held_out: int
    sample_size_assessment: str  # "sufficient", "low", "insufficient"
    available_years_found: list[int]
    expected_window_years: list[int]
    missing_years: list[int]
    coverage_warnings: list[str] = field(default_factory=list)


def compute_recurrence_intervals(
    papers: Sequence[Paper],
    distinct_years: list[int],
) -> list[TopicRecurrenceStats]:
    """Calculate recurrence intervals, frequency, and streak metrics per topic."""
    total_years = len(distinct_years)
    all_qs: list[Question] = [q for p in papers for q in p.questions]
    total_q_all = len(all_qs)
    total_m_all = sum(float(q.effective_marks) for q in all_qs)

    topic_buckets: dict[str, list[Question]] = {}
    for q in all_qs:
        topic_name = q.topic or "Unclassified"
        topic_buckets.setdefault(topic_name, []).append(q)

    results: list[TopicRecurrenceStats] = []
    latest_year = max(distinct_years) if distinct_years else None

    for topic_name, q_list in topic_buckets.items():
        total_q = len(q_list)
        total_m = sum(float(q.effective_marks) for q in q_list)
        subj = (q_list[0].extra.get("subject") if q_list[0].extra else None) or "Unspecified"

        yearly_counts: dict[int, int] = {}
        for q in q_list:
            if q.year is not None:
                y = int(q.year)
                yearly_counts[y] = yearly_counts.get(y, 0) + 1

        active_years = sorted(yearly_counts.keys())
        recurrence_rate = round(len(active_years) / total_years, 4) if total_years > 0 else 0.0

        # Calculate max gap and average interval
        if len(active_years) <= 1:
            max_gap = total_years
            avg_interval = float(total_years) if total_years > 0 else 1.0
        else:
            gaps = [active_years[i] - active_years[i - 1] for i in range(1, len(active_years))]
            max_gap = max(gaps)
            avg_interval = round(sum(gaps) / len(gaps), 2)

        # Calculate current streak ending at latest year
        streak = 0
        if latest_year is not None:
            curr = latest_year
            while curr in yearly_counts and yearly_counts[curr] > 0:
                streak += 1
                curr -= 1

        results.append(
            TopicRecurrenceStats(
                topic=topic_name,
                subject=subj,
                total_questions=total_q,
                total_marks=total_m,
                question_share=round(total_q / total_q_all, 4) if total_q_all > 0 else 0.0,
                marks_share=round(total_m / total_m_all, 4) if total_m_all > 0 else 0.0,
                years_active=active_years,
                recurrence_rate=recurrence_rate,
                avg_interval_years=avg_interval,
                max_gap_years=max_gap,
                current_streak_years=streak,
                yearly_counts=yearly_counts,
            )
        )

    results.sort(key=lambda r: (-r.total_questions, -r.recurrence_rate, r.topic))
    return results


def compute_yoy_changes(
    recurrence_stats: Sequence[TopicRecurrenceStats],
    distinct_years: list[int],
) -> list[YoYTopicChange]:
    """Calculate Year-over-Year frequency changes and trajectory indicators."""
    if len(distinct_years) < 2:
        return []

    sorted_years = sorted(distinct_years)
    consecutive_pairs = list(zip(sorted_years[:-1], sorted_years[1:]))

    changes: list[YoYTopicChange] = []
    for stat in recurrence_stats:
        for y1, y2 in consecutive_pairs:
            c1 = stat.yearly_counts.get(y1, 0)
            c2 = stat.yearly_counts.get(y2, 0)
            delta = c2 - c1

            if c1 == 0 and c2 == 0:
                continue

            if c1 == 0 and c2 > 0:
                pct = None
                traj = "new_entry"
            elif c1 > 0 and c2 == 0:
                pct = -100.0
                traj = "dormant"
            elif delta > 0:
                pct = round(((c2 - c1) / c1) * 100.0, 1)
                traj = "rising"
            elif delta < 0:
                pct = round(((c2 - c1) / c1) * 100.0, 1)
                traj = "falling"
            else:
                pct = 0.0
                traj = "stable"

            changes.append(
                YoYTopicChange(
                    topic=stat.topic,
                    from_year=y1,
                    to_year=y2,
                    from_count=c1,
                    to_count=c2,
                    delta=delta,
                    pct_change=pct,
                    trajectory=traj,
                )
            )

    return changes


def compute_difficulty_distribution(
    questions: Sequence[Question],
) -> list[DifficultyDistributionItem]:
    """Aggregate questions and marks by difficulty level."""
    total_q = len(questions)
    total_m = sum(float(q.effective_marks) for q in questions)

    buckets: dict[str, list[Question]] = {}
    for q in questions:
        diff = (q.extra.get("difficulty") if q.extra else None) or "unspecified"
        diff_norm = diff.strip().lower()
        if diff_norm not in ("easy", "medium", "hard"):
            diff_norm = "unspecified"
        buckets.setdefault(diff_norm, []).append(q)

    # Deterministic order
    order = ["easy", "medium", "hard", "unspecified"]
    results: list[DifficultyDistributionItem] = []

    for d in order:
        q_list = buckets.get(d, [])
        cnt = len(q_list)
        m = sum(float(q.effective_marks) for q in q_list)
        yearly: dict[int, int] = {}
        for q in q_list:
            if q.year is not None:
                yearly[int(q.year)] = yearly.get(int(q.year), 0) + 1

        results.append(
            DifficultyDistributionItem(
                difficulty=d,
                questions=cnt,
                question_share=round(cnt / total_q, 4) if total_q > 0 else 0.0,
                marks=m,
                marks_share=round(m / total_m, 4) if total_m > 0 else 0.0,
                yearly_counts=yearly,
            )
        )

    return results


def compute_high_yield_intelligence(
    recurrence_stats: Sequence[TopicRecurrenceStats],
    yoy_changes: Sequence[YoYTopicChange],
    distinct_years: list[int],
) -> HighYieldIntelligenceReport:
    """Generate evidence-based high-yield topic ranking without predictive claims."""
    if not recurrence_stats:
        return HighYieldIntelligenceReport()

    num_topics = len(recurrence_stats)
    expected_equal_share = 1.0 / num_topics if num_topics > 0 else 1.0
    latest_year = max(distinct_years) if distinct_years else None
    prev_year = sorted(distinct_years)[-2] if len(distinct_years) >= 2 else None

    # Topic -> latest trajectory
    latest_traj: dict[str, str] = {}
    if prev_year is not None and latest_year is not None:
        for ch in yoy_changes:
            if ch.from_year == prev_year and ch.to_year == latest_year:
                latest_traj[ch.topic] = ch.trajectory

    ranked: list[HighYieldTopicRanking] = []
    for stat in recurrence_stats:
        # 1. Weightage score (0 to 100): marks share relative to expected uniform distribution
        weightage_mult = (stat.marks_share / expected_equal_share) if expected_equal_share > 0 else 1.0
        weightage_score = min(100.0, weightage_mult * 50.0)

        # 2. Recurrence score (0 to 100): fraction of available years present
        recurrence_score = stat.recurrence_rate * 100.0

        # 3. Frequency score (0 to 100): average questions per year normalized (3 q/yr = 100)
        avg_q_per_year = stat.total_questions / len(distinct_years) if distinct_years else stat.total_questions
        freq_score = min(100.0, (avg_q_per_year / 3.0) * 100.0)

        # 4. Momentum score (0 to 100)
        traj = latest_traj.get(stat.topic, "stable")
        if traj in ("rising", "new_entry"):
            momentum_score = 80.0
        elif traj == "stable":
            momentum_score = 50.0
        else:
            momentum_score = 25.0

        # Composite High-Yield Index (HYI)
        hyi = round(
            0.40 * weightage_score
            + 0.35 * recurrence_score
            + 0.15 * freq_score
            + 0.10 * momentum_score,
            1,
        )

        # Tier assignment
        if hyi >= 65.0 and stat.recurrence_rate >= 0.50:
            tier = "Tier 1: High Yield (Core Focus)"
            rec_focus = "Mandatory mastery: historically tested every session with heavy marks weightage."
        elif hyi >= 40.0:
            tier = "Tier 2: Moderate Yield (Important)"
            rec_focus = "Regular topic: test-tested in majority of years; solve standard PYQs."
        else:
            tier = "Tier 3: Low Yield (Sporadic)"
            rec_focus = "Sporadic occurrence: review core formulas and definitions."

        ranked.append(
            HighYieldTopicRanking(
                rank=0,  # populated after sorting
                topic=stat.topic,
                subject=stat.subject,
                high_yield_score=hyi,
                yield_tier=tier,
                recurrence_rate=stat.recurrence_rate,
                total_questions=stat.total_questions,
                question_share=stat.question_share,
                total_marks=stat.total_marks,
                marks_share=stat.marks_share,
                momentum=traj,
                recommended_focus=rec_focus,
            )
        )

    # Sort descending by high yield score
    ranked.sort(key=lambda r: (-r.high_yield_score, -r.recurrence_rate, -r.total_questions))
    for idx, item in enumerate(ranked, start=1):
        item.rank = idx

    # Validation against held-out historical data (if >= 4 years exist)
    held_out_corr: float | None = None
    val_note: str | None = None
    if len(distinct_years) >= 4:
        mid = len(distinct_years) // 2
        earlier_years = distinct_years[:mid]
        latter_years = distinct_years[mid:]

        earlier_counts = {
            s.topic: sum(s.yearly_counts.get(y, 0) for y in earlier_years)
            for s in recurrence_stats
        }
        latter_counts = {
            s.topic: sum(s.yearly_counts.get(y, 0) for y in latter_years)
            for s in recurrence_stats
        }

        # Calculate Pearson/Spearman rank correlation
        topics = list(earlier_counts.keys())
        x = [earlier_counts[t] for t in topics]
        y = [latter_counts[t] for t in topics]
        n = len(topics)
        if n >= 3 and sum(x) > 0 and sum(y) > 0:
            mean_x = sum(x) / n
            mean_y = sum(y) / n
            num = sum((x[i] - mean_x) * (y[i] - mean_y) for i in range(n))
            den_x = math.sqrt(sum((x[i] - mean_x) ** 2 for i in range(n)))
            den_y = math.sqrt(sum((y[i] - mean_y) ** 2 for i in range(n)))
            if den_x > 0 and den_y > 0:
                held_out_corr = round(num / (den_x * den_y), 3)
                val_note = (
                    f"Historical split-half correlation between {earlier_years} and {latter_years} "
                    f"is r = {held_out_corr}. Demonstrates historical topic persistence without claiming future guarantees."
                )
    else:
        val_note = "Insufficient distinct historical years (< 4) for held-out cross-year validation."

    t1 = sum(1 for r in ranked if "Tier 1" in r.yield_tier)
    t2 = sum(1 for r in ranked if "Tier 2" in r.yield_tier)
    t3 = sum(1 for r in ranked if "Tier 3" in r.yield_tier)

    return HighYieldIntelligenceReport(
        is_prediction=False,
        disclaimer=PREDICTION_DISCLAIMER,
        total_topics_evaluated=len(ranked),
        tier_1_count=t1,
        tier_2_count=t2,
        tier_3_count=t3,
        ranked_topics=ranked,
        held_out_validation_correlation=held_out_corr,
        validation_note=val_note,
    )


def audit_data_quality_safeguards(
    is_critic_verified_only: bool,
    total_verified_questions: int,
    total_unverified_questions: int,
    available_years: list[int],
    start_year: int | None,
    end_year: int | None,
) -> DataQualitySafeguards:
    """Audit dataset coverage and construct evidence-based warnings and assessments."""
    expected_years: list[int] = []
    missing_years: list[int] = []

    if start_year is not None and end_year is not None and start_year <= end_year:
        expected_years = list(range(start_year, end_year + 1))
        avail_set = set(available_years)
        missing_years = [y for y in expected_years if y not in avail_set]

    warnings: list[str] = []

    # Sample size assessment
    if total_verified_questions >= 30 and len(available_years) >= 2:
        sample_assessment = "sufficient"
    elif total_verified_questions >= 10:
        sample_assessment = "low"
        warnings.append(
            f"Sample size is low ({total_verified_questions} verified questions). Trend confidence is restricted."
        )
    else:
        sample_assessment = "insufficient"
        warnings.append(
            f"Sample size is insufficient ({total_verified_questions} verified questions). "
            "Statistical aggregations may not reflect complete exam patterns."
        )

    if missing_years:
        warnings.append(
            f"Historical coverage has gaps: Missing data for years {missing_years} within "
            f"window {start_year}–{end_year}."
        )

    if total_unverified_questions > 0 and is_critic_verified_only:
        warnings.append(
            f"{total_unverified_questions} auto-validated or unverified questions were excluded "
            "from approved analytics under Phase 2 quality safeguards."
        )

    return DataQualitySafeguards(
        is_critic_verified_only=is_critic_verified_only,
        total_verified_questions_evaluated=total_verified_questions,
        total_unverified_questions_held_out=total_unverified_questions,
        sample_size_assessment=sample_assessment,
        available_years_found=sorted(available_years),
        expected_window_years=expected_years,
        missing_years=missing_years,
        coverage_warnings=warnings,
    )
