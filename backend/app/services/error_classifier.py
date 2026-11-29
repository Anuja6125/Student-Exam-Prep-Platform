"""Deterministic Root-Cause Error Classifier for SEPP Student Telemetry.

Classifies incorrect student responses into grounded, observable error categories:
- time_pressure_related
- calculation_error
- formula_misapplication
- misreading_question
- conceptual_gap
- unclassified

Rules are strictly observable and deterministic without psychological speculation.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.schemas.student_memory import RootCauseCategory

NEGATIVE_CONSTRAINT_PATTERN = re.compile(
    r"\b(NOT|INCORRECT|EXCEPT|FALSE|WRONG|UNTRUE|CANNOT|NEITHER)\b",
    re.IGNORECASE,
)


class DeterministicErrorClassifier:
    """Deterministic classifier evaluating incorrect attempts against known error patterns."""

    @classmethod
    def classify_error(
        cls,
        *,
        question_stem: str,
        question_type: str,
        student_answer: str | None,
        correct_answer: str,
        time_spent_seconds: float,
        is_under_time_pressure: bool,
        concept_historical_accuracy: float | None = None,
        concept_attempt_count: int = 0,
        options_data: list[dict[str, Any]] | None = None,
    ) -> tuple[RootCauseCategory, str]:
        """Classify an incorrect response and return (error_category, reasoning)."""
        if not student_answer:
            return "unclassified", "Question was left unanswered or skipped."

        clean_stem = (question_stem or "").strip()
        student_ans = str(student_answer).strip()
        correct_ans = str(correct_answer).strip()

        # 1. Time pressure rule: Rapid response under exam time crunch
        if is_under_time_pressure and time_spent_seconds < 20.0:
            return (
                "time_pressure_related",
                f"Incorrect response submitted under rapid pace ({time_spent_seconds:.1f}s) "
                f"during the final high-pressure phase of the examination.",
            )

        # 2. Misreading Question Rule: Negation in stem
        has_negative_constraint = bool(NEGATIVE_CONSTRAINT_PATTERN.search(clean_stem))
        if has_negative_constraint:
            return (
                "misreading_question",
                "Question stem contains negative constraint ('NOT', 'INCORRECT', 'EXCEPT', 'FALSE'). "
                "Response indicates oversight of negative condition in question formulation.",
            )

        # 3. Numerical checks: Calculation error vs Formula misapplication
        student_num = cls._extract_number(student_ans)
        correct_num = cls._extract_number(correct_ans)

        if student_num is not None and correct_num is not None and correct_num != 0.0:
            # Check sign error
            if math.isclose(student_num, -correct_num, rel_tol=1e-3, abs_tol=1e-4):
                return (
                    "calculation_error",
                    f"Selected value ({student_num}) is the exact algebraic negation (-1x) of the correct answer ({correct_num}).",
                )

            # Check order of magnitude (power of 10)
            ratio = abs(student_num / correct_num)
            if math.isclose(ratio, 10.0, rel_tol=1e-3) or math.isclose(ratio, 0.1, rel_tol=1e-3) or \
               math.isclose(ratio, 100.0, rel_tol=1e-3) or math.isclose(ratio, 0.01, rel_tol=1e-3):
                return (
                    "calculation_error",
                    f"Selected value ({student_num}) differs from correct answer ({correct_num}) by an exact decimal scale (factor of 10^k).",
                )

            # Check reciprocal / inversion (e.g. R/V instead of V/R)
            if student_num != 0.0 and math.isclose(student_num, 1.0 / correct_num, rel_tol=0.05):
                return (
                    "formula_misapplication",
                    f"Selected value ({student_num}) matches the exact reciprocal (1/x) of the correct answer ({correct_num}), indicating inverted ratio in formula.",
                )

            # Check missing factor of 2 or 1/2 (e.g. 1/2 m v^2 vs m v^2, or 2 pi vs pi)
            if math.isclose(ratio, 2.0, rel_tol=1e-3) or math.isclose(ratio, 0.5, rel_tol=1e-3):
                return (
                    "formula_misapplication",
                    f"Selected value ({student_num}) differs from correct answer ({correct_num}) by a factor of 2 (missing or surplus 1/2 factor).",
                )

            # Check missing square / square root
            if correct_num > 0 and student_num > 0:
                if math.isclose(student_num, correct_num ** 2, rel_tol=0.05) or math.isclose(student_num, math.sqrt(correct_num), rel_tol=0.05):
                    return (
                        "formula_misapplication",
                        f"Selected value ({student_num}) matches quadratic power or root of correct answer ({correct_num}), indicating missing square in formula.",
                    )

            # Small numerical arithmetic deviation
            if abs(student_num - correct_num) / abs(correct_num) < 0.20:
                return (
                    "calculation_error",
                    f"Selected value ({student_num}) is close to correct answer ({correct_num}) within 20% margin, indicating intermediate arithmetic error.",
                )

        # 4. Conceptual Gap: Persistent low concept accuracy or repeated misconceptions
        if concept_historical_accuracy is not None and concept_attempt_count >= 2 and concept_historical_accuracy < 40.0:
            return (
                "conceptual_gap",
                f"Historical concept accuracy is {concept_historical_accuracy:.1f}% across {concept_attempt_count} attempts, indicating foundational conceptual gap.",
            )

        # 5. Fallback: Deterministic unclassified
        return (
            "unclassified",
            "Error pattern does not unambiguously match calculation slip, formula inversion, negative constraint oversight, or rapid time crunch.",
        )

    @staticmethod
    def _extract_number(val: str) -> float | None:
        """Attempt to extract a floating point number from string."""
        try:
            return float(val)
        except (ValueError, TypeError):
            pass
        # Try finding first float in string
        match = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", val)
        if match:
            try:
                num = float(match.group(0))
                if math.isfinite(num):
                    return num
            except ValueError:
                pass
        return None
