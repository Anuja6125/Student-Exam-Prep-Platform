"""Deterministic Question Archetype Classifier for SEPP Phase 2.

Classifies competitive examination questions into canonical MCQ archetypes:
1. Numerical-value questions (`numerical`)
2. Assertion-reasoning questions (`assertion_reasoning`)
3. Match-the-following questions (`match_the_following`)
4. Multi-statement questions (`multi_statement`)
5. Conceptual MCQs (`conceptual`)

Operates deterministically using pattern heuristics and regex rules with zero LLM costs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Any

from pyqs.models import Question


class MCQArchetype(str, Enum):
    """Canonical question archetypes in competitive Indian exams (JEE, NEET, UPSC, CBSE)."""

    NUMERICAL = "numerical"
    ASSERTION_REASONING = "assertion_reasoning"
    MATCH_THE_FOLLOWING = "match_the_following"
    MULTI_STATEMENT = "multi_statement"
    CONCEPTUAL = "conceptual"


ARCHETYPE_DISPLAY_NAMES: dict[MCQArchetype, str] = {
    MCQArchetype.NUMERICAL: "Numerical-Value Questions",
    MCQArchetype.ASSERTION_REASONING: "Assertion-Reasoning",
    MCQArchetype.MATCH_THE_FOLLOWING: "Match the Following",
    MCQArchetype.MULTI_STATEMENT: "Multi-Statement Questions",
    MCQArchetype.CONCEPTUAL: "Conceptual MCQs",
}


@dataclass(frozen=True)
class ArchetypeClassificationResult:
    """Outcome of deterministic archetype classification for one question."""

    archetype: MCQArchetype
    confidence: float
    matched_rule: str
    is_deterministic: bool = True


# Pre-compiled regular expressions for sub-millisecond evaluation
_RE_ASSERTION_REASON = re.compile(
    r"(?:\bassertion\s*[:(]|\bassertion\s*[-–—]|\(A\)\s*Assertion|\bassertion\b[\s\S]{1,500}\breason\b)",
    re.IGNORECASE,
)
_RE_ASSERTION_EXPLICIT = re.compile(r"\bassertion\s*[:(]", re.IGNORECASE)
_RE_REASON_EXPLICIT = re.compile(r"\breason\s*[:(]", re.IGNORECASE)

_RE_MATCH_FOLLOWING = re.compile(
    r"(?:match\s+(?:the\s+)?(?:list|column)|match\s+column\s*[-–—]?\s*[i1]|list\s*[-–—]?\s*i\b[\s\S]{1,500}list\s*[-–—]?\s*ii\b|column\s*[-–—]?\s*i\b[\s\S]{1,500}column\s*[-–—]?\s*ii\b)",
    re.IGNORECASE,
)

_RE_MULTI_STATEMENT = re.compile(
    r"(?:statement\s*[-–—]?\s*i\b[\s\S]{1,500}statement\s*[-–—]?\s*ii\b|"
    r"given\s+below\s+are\s+two\s+statements|"
    r"which\s+of\s+the\s+(?:above\s+)?statements\s+(?:is|are)\s+correct|"
    r"consider\s+the\s+following\s+statements|"
    r"choose\s+the\s+correct\s+answer\s+from\s+the\s+options\s+given\s+below)",
    re.IGNORECASE,
)

_RE_NUMERICAL_STEM = re.compile(
    r"(?:rounded\s+off\s+to\s+(?:the\s+)?nearest\s+integer|"
    r"nearest\s+integer|"
    r"integer\s+part\s+is|"
    r"value\s+of\s+[\s\S]{1,40}\s+is\s*_{2,}|"
    r"the\s+value\s+is\s*_{2,}|"
    r"is\s+equal\s+to\s*_{2,})",
    re.IGNORECASE,
)


def classify_question_archetype(
    question_type: str | None,
    stem_text: str | None,
    assertion: str | None = None,
    reason: str | None = None,
    options_count: int = 0,
    options_texts: Sequence[str] | None = None,
    format_data: dict[str, Any] | None = None,
) -> ArchetypeClassificationResult:
    """Classify a question into one of the 5 canonical MCQ archetypes using deterministic rules."""
    q_type = (question_type or "").strip().lower()
    text = (stem_text or "").strip()
    fmt = format_data or {}

    # Rule 1: Numerical-value questions
    if q_type in ("numerical", "integer", "numeric_val"):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.NUMERICAL,
            confidence=1.0,
            matched_rule="question_type_numerical",
        )
    if "numerical" in fmt or "numerical_answer" in fmt or "exact_value" in fmt:
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.NUMERICAL,
            confidence=0.98,
            matched_rule="format_data_numerical",
        )
    if options_count == 0 and _RE_NUMERICAL_STEM.search(text):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.NUMERICAL,
            confidence=0.95,
            matched_rule="options_empty_and_numerical_stem",
        )

    # Rule 2: Assertion-Reasoning
    if q_type in ("assertion_reason", "assertion_reasoning"):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.ASSERTION_REASONING,
            confidence=1.0,
            matched_rule="question_type_assertion_reason",
        )
    if (assertion and reason) or ("assertion" in fmt and "reason" in fmt):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.ASSERTION_REASONING,
            confidence=0.98,
            matched_rule="assertion_reason_fields_present",
        )
    if _RE_ASSERTION_EXPLICIT.search(text) and _RE_REASON_EXPLICIT.search(text):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.ASSERTION_REASONING,
            confidence=0.95,
            matched_rule="stem_contains_assertion_and_reason",
        )

    # Rule 3: Match the Following
    if q_type in ("match_following", "match_the_following", "matching", "match"):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.MATCH_THE_FOLLOWING,
            confidence=1.0,
            matched_rule="question_type_matching",
        )
    if "match_pairs" in fmt or "column_i" in fmt:
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.MATCH_THE_FOLLOWING,
            confidence=0.98,
            matched_rule="format_data_match_pairs",
        )
    if _RE_MATCH_FOLLOWING.search(text):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.MATCH_THE_FOLLOWING,
            confidence=0.92,
            matched_rule="stem_contains_match_list_column_pattern",
        )

    # Rule 4: Multi-Statement Questions
    if q_type in ("multi_statement", "statements"):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.MULTI_STATEMENT,
            confidence=1.0,
            matched_rule="question_type_multi_statement",
        )
    if _RE_MULTI_STATEMENT.search(text):
        return ArchetypeClassificationResult(
            archetype=MCQArchetype.MULTI_STATEMENT,
            confidence=0.90,
            matched_rule="stem_contains_multi_statement_indicators",
        )

    # Check option patterns for multi-statement indicators (e.g., "(1) Only I and II")
    if options_texts:
        multi_stmt_opt_count = sum(
            1
            for opt in options_texts
            if re.search(
                r"\b(?:only\s+[iIvVxX0-9]+|both\s+statement|neither\s+statement|[iI]\s+and\s+[iI]{2})\b",
                opt,
                re.IGNORECASE,
            )
        )
        if multi_stmt_opt_count >= 2:
            return ArchetypeClassificationResult(
                archetype=MCQArchetype.MULTI_STATEMENT,
                confidence=0.88,
                matched_rule="options_contain_statement_combination_patterns",
            )

    # Rule 5: Fallback to Conceptual MCQs
    return ArchetypeClassificationResult(
        archetype=MCQArchetype.CONCEPTUAL,
        confidence=0.90,
        matched_rule="standard_conceptual_mcq_default",
    )


def classify_pyqs_question(q: Question) -> ArchetypeClassificationResult:
    """Classify a `pyqs.models.Question` instance into an MCQ archetype."""
    q_type = q.type
    extra = q.extra or {}
    sepp_type = extra.get("sepp_question_type") or q_type

    options_texts = [opt.text for opt in q.options if opt and opt.text]
    format_data = extra.get("format_data") if isinstance(extra.get("format_data"), dict) else None

    return classify_question_archetype(
        question_type=sepp_type,
        stem_text=q.text,
        assertion=q.assertion,
        reason=q.reason,
        options_count=len(q.options),
        options_texts=options_texts,
        format_data=format_data,
    )


@dataclass
class ArchetypeItemStats:
    """Aggregated statistics for a single archetype."""

    archetype: str
    display_name: str
    total_questions: int = 0
    question_share: float = 0.0
    total_marks: float = 0.0
    marks_share: float = 0.0
    yearly_counts: dict[int, int] = field(default_factory=dict)
    trend_direction: str = "stable"


def analyze_question_archetypes(questions: Sequence[Question]) -> list[ArchetypeItemStats]:
    """Aggregate questions by archetype with counts, shares, marks, and year distribution."""
    total_q = len(questions)
    total_m = sum(float(q.effective_marks) for q in questions)

    buckets: dict[MCQArchetype, list[Question]] = {arch: [] for arch in MCQArchetype}

    for q in questions:
        res = classify_pyqs_question(q)
        buckets[res.archetype].append(q)

    results: list[ArchetypeItemStats] = []
    for arch in MCQArchetype:
        q_list = buckets[arch]
        count = len(q_list)
        marks = sum(float(q.effective_marks) for q in q_list)
        q_share = round(count / total_q, 4) if total_q > 0 else 0.0
        m_share = round(marks / total_m, 4) if total_m > 0 else 0.0

        yearly_counts: dict[int, int] = {}
        for q in q_list:
            if q.year is not None:
                yearly_counts[int(q.year)] = yearly_counts.get(int(q.year), 0) + 1

        # Calculate trend direction if multi-year data exists
        trend_dir = "stable"
        years_sorted = sorted(yearly_counts.keys())
        if len(years_sorted) >= 2:
            first_half = years_sorted[: len(years_sorted) // 2]
            second_half = years_sorted[len(years_sorted) // 2 :]
            first_avg = sum(yearly_counts[y] for y in first_half) / len(first_half)
            second_avg = sum(yearly_counts[y] for y in second_half) / len(second_half)
            if second_avg > first_avg * 1.15:
                trend_dir = "increasing"
            elif second_avg < first_avg * 0.85:
                trend_dir = "decreasing"

        results.append(
            ArchetypeItemStats(
                archetype=arch.value,
                display_name=ARCHETYPE_DISPLAY_NAMES[arch],
                total_questions=count,
                question_share=q_share,
                total_marks=marks,
                marks_share=m_share,
                yearly_counts=yearly_counts,
                trend_direction=trend_dir,
            )
        )

    # Sort descending by question count
    results.sort(key=lambda r: (-r.total_questions, r.display_name))
    return results
