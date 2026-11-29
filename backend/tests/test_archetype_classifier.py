"""Unit tests for the Deterministic Question Archetype Classifier."""

from pyqs.models import Option, Question
import pytest

from app.services.archetype_classifier import (
    ARCHETYPE_DISPLAY_NAMES,
    MCQArchetype,
    analyze_question_archetypes,
    classify_pyqs_question,
    classify_question_archetype,
)


def test_classify_numerical_archetype_variations() -> None:
    """Numerical questions should be identified via type, format_data, or stem patterns."""
    # By type
    res1 = classify_question_archetype(
        question_type="numerical",
        stem_text="Find the resistance in ohms.",
    )
    assert res1.archetype == MCQArchetype.NUMERICAL
    assert res1.confidence == 1.0

    # By format_data
    res2 = classify_question_archetype(
        question_type="mcq_single",
        stem_text="Calculate the magnetic moment.",
        format_data={"numerical": {"exact_value": 42}},
    )
    assert res2.archetype == MCQArchetype.NUMERICAL

    # By stem regex without options
    res3 = classify_question_archetype(
        question_type=None,
        stem_text="A particle moves along a straight line. The velocity is rounded off to nearest integer.",
        options_count=0,
    )
    assert res3.archetype == MCQArchetype.NUMERICAL


def test_classify_assertion_reasoning_archetype_variations() -> None:
    """Assertion-reasoning questions should be identified via type, fields, or stem patterns."""
    # By type
    res1 = classify_question_archetype(
        question_type="assertion_reason",
        stem_text="Some text",
    )
    assert res1.archetype == MCQArchetype.ASSERTION_REASONING

    # By explicit fields
    res2 = classify_question_archetype(
        question_type="mcq_single",
        stem_text="Consider the statements below",
        assertion="Electric field inside conductor is zero.",
        reason="Charges reside only on surface.",
    )
    assert res2.archetype == MCQArchetype.ASSERTION_REASONING

    # By stem text regex
    res3 = classify_question_archetype(
        question_type="mcq_single",
        stem_text="Assertion (A): Work done by friction is non-conservative.\nReason (R): It dissipates energy as heat.",
    )
    assert res3.archetype == MCQArchetype.ASSERTION_REASONING


def test_classify_match_the_following_archetype_variations() -> None:
    """Match-the-following questions should be identified via type, format_data, or stem patterns."""
    # By type
    res1 = classify_question_archetype(
        question_type="match_following",
        stem_text="General stem",
    )
    assert res1.archetype == MCQArchetype.MATCH_THE_FOLLOWING

    # By format_data
    res2 = classify_question_archetype(
        question_type="mcq_single",
        stem_text="Match the physical quantities",
        format_data={"match_pairs": [{"left": "Force", "right": "Newton"}]},
    )
    assert res2.archetype == MCQArchetype.MATCH_THE_FOLLOWING

    # By stem text pattern
    res3 = classify_question_archetype(
        question_type="mcq_single",
        stem_text="Match List-I with List-II and select the correct option using the codes given below.",
    )
    assert res3.archetype == MCQArchetype.MATCH_THE_FOLLOWING


def test_classify_multi_statement_archetype_variations() -> None:
    """Multi-statement questions should be identified via type, stem patterns, or options."""
    # By type
    res1 = classify_question_archetype(
        question_type="multi_statement",
        stem_text="Some stem",
    )
    assert res1.archetype == MCQArchetype.MULTI_STATEMENT

    # By stem text regex
    res2 = classify_question_archetype(
        question_type="mcq_single",
        stem_text="Given below are two statements:\nStatement I: Bohr model explains hydrogen spectrum.\nStatement II: It explains Zeeman effect.",
    )
    assert res2.archetype == MCQArchetype.MULTI_STATEMENT

    # By option combinations
    res3 = classify_question_archetype(
        question_type="mcq_single",
        stem_text="Consider the reactions of alkali metals.",
        options_texts=["Only I and II", "Only II and III", "Both Statement I and II are correct", "Neither is correct"],
    )
    assert res3.archetype == MCQArchetype.MULTI_STATEMENT


def test_classify_conceptual_fallback() -> None:
    """Standard multiple-choice questions default to Conceptual archetype."""
    res = classify_question_archetype(
        question_type="mcq_single",
        stem_text="The dimensional formula of Planck's constant is:",
        options_count=4,
        options_texts=["[ML^2T^-1]", "[MLT^-1]", "[ML^2T^-2]", "[ML^-1T^-1]"],
    )
    assert res.archetype == MCQArchetype.CONCEPTUAL
    assert res.confidence >= 0.85


def test_analyze_question_archetypes_aggregation_and_trends() -> None:
    """Batch analysis should aggregate shares, marks, and detect increasing/decreasing trends."""
    questions: list[Question] = []

    # 3 Numerical questions in 2023 (1) and 2024 (2) -> increasing trend
    for y in [2023, 2024, 2024]:
        q = Question(
            id=f"num_{y}",
            type="numerical",
            marks=4.0,
            text=f"Find the integer value in {y}.",
            extra={"sepp_question_type": "numerical"},
        )
        q.year = y
        questions.append(q)

    # 2 Conceptual questions in 2023 (1) and 2024 (1) -> stable trend
    for y in [2023, 2024]:
        q = Question(
            id=f"con_{y}",
            type="mcq",
            marks=4.0,
            text=f"Which property is intensive in {y}?",
            options=[Option(label="A", text="Pressure"), Option(label="B", text="Volume")],
            extra={"sepp_question_type": "mcq_single"},
        )
        q.year = y
        questions.append(q)

    results = analyze_question_archetypes(questions)
    assert len(results) == len(MCQArchetype)

    by_arch = {r.archetype: r for r in results}
    num_stat = by_arch["numerical"]
    assert num_stat.total_questions == 3
    assert num_stat.total_marks == 12.0
    assert num_stat.question_share == 0.6
    assert num_stat.yearly_counts == {2023: 1, 2024: 2}
    assert num_stat.trend_direction == "increasing"

    con_stat = by_arch["conceptual"]
    assert con_stat.total_questions == 2
    assert con_stat.total_marks == 8.0
    assert con_stat.question_share == 0.4
    assert con_stat.yearly_counts == {2023: 1, 2024: 1}
    assert con_stat.trend_direction == "stable"
