"""Unit tests for the Trend Intelligence Engine (recurrence, YoY, high-yield, safeguards)."""

from pyqs.models import Paper, Question
import pytest

from app.services.trend_intelligence import (
    PREDICTION_DISCLAIMER,
    audit_data_quality_safeguards,
    compute_difficulty_distribution,
    compute_high_yield_intelligence,
    compute_recurrence_intervals,
    compute_yoy_changes,
)


def _make_sample_paper(year: int, topic: str, count: int, difficulty: str = "medium") -> Paper:
    """Helper to build a mock Paper with questions in a specific topic."""
    p = Paper(
        path=f"paper_{year}.pdf",
        exam="JEE Main",
        year=year,
        subject="Physics",
        board="NTA",
        title=f"JEE Main {year}",
    )
    for i in range(count):
        q = Question(
            id=f"q_{year}_{i}",
            type="mcq",
            marks=4.0,
            text=f"Question {i} in {year} on {topic}",
            topic=topic,
            extra={"subject": "Physics", "difficulty": difficulty, "validation_status": "verified"},
        )
        p.add(q)
    return p


def test_compute_recurrence_intervals_and_streaks() -> None:
    """Topics appearing every year have recurrence_rate=1.0 and streak=total_years."""
    years = [2022, 2023, 2024]
    papers = [
        _make_sample_paper(2022, "Optics", 3),
        _make_sample_paper(2023, "Optics", 2),
        _make_sample_paper(2024, "Optics", 4),
        _make_sample_paper(2022, "Thermodynamics", 2),
        _make_sample_paper(2024, "Thermodynamics", 2),  # Gap in 2023
    ]

    stats = compute_recurrence_intervals(papers, years)
    by_topic = {s.topic: s for s in stats}

    optics = by_topic["Optics"]
    assert optics.total_questions == 9
    assert optics.years_active == [2022, 2023, 2024]
    assert optics.recurrence_rate == 1.0
    assert optics.current_streak_years == 3
    assert optics.max_gap_years == 1

    thermo = by_topic["Thermodynamics"]
    assert thermo.total_questions == 4
    assert thermo.years_active == [2022, 2024]
    assert round(thermo.recurrence_rate, 2) == 0.67
    assert thermo.max_gap_years == 2
    assert thermo.current_streak_years == 1  # 2024 only


def test_compute_yoy_changes_and_trajectories() -> None:
    """Year-over-Year changes identify rising, falling, and new_entry patterns."""
    years = [2023, 2024]
    papers = [
        _make_sample_paper(2023, "Optics", 2),
        _make_sample_paper(2024, "Optics", 4),  # Rising: +100%
        _make_sample_paper(2023, "Kinematics", 3),
        _make_sample_paper(2024, "Kinematics", 1),  # Falling: -66.7%
        _make_sample_paper(2024, "Nuclear Physics", 2),  # New entry
    ]

    stats = compute_recurrence_intervals(papers, years)
    changes = compute_yoy_changes(stats, years)
    by_topic = {c.topic: c for c in changes}

    opt = by_topic["Optics"]
    assert opt.delta == 2
    assert opt.pct_change == 100.0
    assert opt.trajectory == "rising"

    kin = by_topic["Kinematics"]
    assert kin.delta == -2
    assert kin.pct_change == -66.7
    assert kin.trajectory == "falling"

    nuc = by_topic["Nuclear Physics"]
    assert nuc.from_count == 0
    assert nuc.to_count == 2
    assert nuc.trajectory == "new_entry"


def test_compute_difficulty_distribution() -> None:
    """Aggregates difficulty buckets with proper shares and marks."""
    questions: list[Question] = []
    for d, cnt in [("easy", 5), ("medium", 10), ("hard", 5)]:
        for i in range(cnt):
            q = Question(
                id=f"q_{d}_{i}",
                type="mcq",
                marks=4.0,
                text="stem",
                extra={"difficulty": d},
            )
            q.year = 2024
            questions.append(q)

    diffs = compute_difficulty_distribution(questions)
    by_diff = {d.difficulty: d for d in diffs}

    assert by_diff["easy"].questions == 5
    assert by_diff["easy"].question_share == 0.25
    assert by_diff["medium"].questions == 10
    assert by_diff["medium"].question_share == 0.50
    assert by_diff["hard"].questions == 5
    assert by_diff["hard"].question_share == 0.25


def test_compute_high_yield_intelligence_and_safety_disclaimers() -> None:
    """High-yield intelligence ranks topics into tiers and includes explicit disclaimers."""
    years = [2021, 2022, 2023, 2024]
    papers = [
        # Optics: persistent high weightage (4 questions every year)
        _make_sample_paper(2021, "Optics", 4),
        _make_sample_paper(2022, "Optics", 4),
        _make_sample_paper(2023, "Optics", 4),
        _make_sample_paper(2024, "Optics", 4),
        # Current Electricity: medium weightage
        _make_sample_paper(2022, "Current Electricity", 2),
        _make_sample_paper(2024, "Current Electricity", 2),
        # Magnetism: sporadic (1 question in 2021 only)
        _make_sample_paper(2021, "Magnetism", 1),
    ]

    stats = compute_recurrence_intervals(papers, years)
    changes = compute_yoy_changes(stats, years)
    report = compute_high_yield_intelligence(stats, changes, years)

    # Verification of safeguards
    assert report.is_prediction is False
    assert report.disclaimer == PREDICTION_DISCLAIMER
    assert len(report.ranked_topics) == 3

    top = report.ranked_topics[0]
    assert top.topic == "Optics"
    assert "Tier 1" in top.yield_tier
    assert top.recurrence_rate == 1.0
    assert top.high_yield_score >= 65.0

    bottom = report.ranked_topics[-1]
    assert bottom.topic == "Magnetism"
    assert "Tier 3" in bottom.yield_tier

    # 4-year validation
    assert report.held_out_validation_correlation is not None


def test_audit_data_quality_safeguards() -> None:
    """Missing years and low sample sizes must generate explicit warnings."""
    # Scenario: window is 2020..2024 (5 years), but only 2023 and 2024 exist, with 8 questions
    safeguards = audit_data_quality_safeguards(
        is_critic_verified_only=True,
        total_verified_questions=8,
        total_unverified_questions=2500,
        available_years=[2023, 2024],
        start_year=2020,
        end_year=2024,
    )

    assert safeguards.is_critic_verified_only is True
    assert safeguards.sample_size_assessment == "insufficient"
    assert safeguards.missing_years == [2020, 2021, 2022]
    assert len(safeguards.coverage_warnings) >= 2

    # Check that warning mentions excluded unverified questions
    has_exclusion_warning = any("excluded" in w.lower() for w in safeguards.coverage_warnings)
    assert has_exclusion_warning
