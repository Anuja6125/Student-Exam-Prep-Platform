"""Unit tests for Phase 12 Independent Critic/Solver Agent (mocked Gemini)."""

import copy
from types import SimpleNamespace

from app.ingestion.critic import (
    CriticSolverAgent,
    IndependentSolveOutput,
    evaluate_safe_math_expression,
)


def _sample_mcq(correct_label: str = "A") -> dict:
    return {
        "question_id": "11111111-1111-4111-8111-111111111101",
        "question_type": "mcq_single",
        "language": "en",
        "content": {"stem": "What is the SI unit of force?", "has_latex": False},
        "options": [
            {"label": "A", "text": "Newton"},
            {"label": "B", "text": "Joule"},
            {"label": "C", "text": "Watt"},
            {"label": "D", "text": "Pascal"},
        ],
        "answer": {"is_dropped": False, "correct_option_labels": [correct_label]},
    }


def _sample_numerical(val: float = 8.0) -> dict:
    return {
        "question_id": "22222222-2222-4222-8222-222222222201",
        "question_type": "numerical",
        "language": "en",
        "content": {"stem": "Find R_eq = 4 + (6*12)/(6+12).", "has_latex": True},
        "answer": {
            "is_dropped": False,
            "numerical": {"exact_value": val, "min_value": val, "max_value": val},
        },
    }


class _FakeGemini:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.last_prompt = ""
        self.models = self

    def generate_content(self, **kwargs):
        self.calls += 1
        self.last_prompt = str(kwargs.get("contents", ""))
        item = self._responses[min(self.calls - 1, len(self._responses) - 1)]
        if isinstance(item, Exception):
            raise item
        return item


def test_correct_mcq_verified_and_blind_prompt_strips_answer() -> None:
    q = _sample_mcq("A")
    original_snapshot = copy.deepcopy(q)
    fake = _FakeGemini(
        [
            SimpleNamespace(
                parsed=IndependentSolveOutput(
                    solvable=True,
                    independent_answer="A",
                    reasoning_summary="Force is measured in Newtons (kg*m/s^2).",
                    confidence_score=0.98,
                )
            )
        ]
    )
    res = CriticSolverAgent(api_key="k", genai_client=fake).verify_question(q)
    assert res.verification_status == "verified"
    assert res.answers_match is True
    assert res.requires_human_review is False
    # Verify blind independence: extracted answer key was NOT sent to Gemini
    assert "correct_option_labels" not in fake.last_prompt
    # Verify original question was never mutated
    assert q == original_snapshot


def test_incorrect_extracted_answer_flagged_as_mismatch() -> None:
    q = _sample_mcq("B")  # Wrong extracted key (Joule)
    fake = _FakeGemini(
        [
            SimpleNamespace(
                parsed=IndependentSolveOutput(
                    solvable=True,
                    independent_answer="A",
                    reasoning_summary="Newton is the SI unit of force.",
                    confidence_score=0.97,
                )
            )
        ]
    )
    res = CriticSolverAgent(api_key="k", genai_client=fake).verify_question(q)
    assert res.verification_status == "answer_mismatch"
    assert res.answers_match is False
    assert res.requires_human_review is True
    # Critic must NOT overwrite original question's answer
    assert q["answer"]["correct_option_labels"] == ["B"]


def test_ambiguous_mcq_multiple_answers() -> None:
    q = _sample_mcq("A")
    fake = _FakeGemini(
        [
            SimpleNamespace(
                parsed=IndependentSolveOutput(
                    solvable=True,
                    is_ambiguous=True,
                    independent_answer="A,B",
                    reasoning_summary="Both A and B satisfy the condition.",
                    identified_issues=["Multiple valid options for single-choice MCQ."],
                    confidence_score=0.85,
                )
            )
        ]
    )
    res = CriticSolverAgent(api_key="k", genai_client=fake).verify_question(q)
    assert res.verification_status == "ambiguous"
    assert res.requires_human_review is True


def test_numerical_question_with_deterministic_python_math_check() -> None:
    assert evaluate_safe_math_expression("4 + (6 * 12) / (6 + 12)") == 8.0
    q = _sample_numerical(8.0)
    fake = _FakeGemini(
        [
            SimpleNamespace(
                parsed=IndependentSolveOutput(
                    solvable=True,
                    independent_answer="8",
                    independent_numeric_value=8.0,
                    python_check_expression="4 + (6 * 12) / (6 + 12)",
                    reasoning_summary="Parallel 6 and 12 gives 4; plus 4 in series gives 8.",
                    confidence_score=0.99,
                )
            )
        ]
    )
    res = CriticSolverAgent(api_key="k", genai_client=fake).verify_question(q)
    assert res.verification_status == "verified"
    assert res.deterministic_math_check_passed is True
    assert res.answers_match is True


def test_incorrect_math_calculation_caught_by_python_verifier() -> None:
    q = _sample_numerical(9.0)
    fake = _FakeGemini(
        [
            SimpleNamespace(
                parsed=IndependentSolveOutput(
                    solvable=True,
                    independent_answer="9",
                    independent_numeric_value=9.0,  # AI miscalculated 4 + 4 as 9!
                    python_check_expression="4 + (6 * 12) / (6 + 12)",
                    reasoning_summary="Miscalculated sum.",
                    confidence_score=0.90,
                )
            )
        ]
    )
    res = CriticSolverAgent(api_key="k", genai_client=fake).verify_question(q)
    assert res.deterministic_math_check_passed is False
    assert res.verification_status == "requires_human_review"
    assert res.requires_human_review is True


def test_missing_diagram_and_incomplete_question() -> None:
    q = _sample_mcq("A")
    fake = _FakeGemini(
        [
            SimpleNamespace(
                parsed=IndependentSolveOutput(
                    solvable=False,
                    missing_context_or_diagram=True,
                    independent_answer=None,
                    reasoning_summary="Question references a circuit diagram that is missing.",
                    identified_issues=["Missing circuit diagram."],
                    confidence_score=0.95,
                )
            )
        ]
    )
    res = CriticSolverAgent(api_key="k", genai_client=fake).verify_question(q)
    assert res.verification_status == "incomplete"
    assert res.requires_human_review is True


def test_malformed_gemini_output_and_retry_limits() -> None:
    q = _sample_mcq("A")
    fake = _FakeGemini([SimpleNamespace(text="NOT_JSON{{{")])
    res = CriticSolverAgent(api_key="k", genai_client=fake, max_retries=2).verify_question(q)
    assert res.verification_status == "error"
    assert res.attempts == 3  # 1 initial + 2 retries
    assert fake.calls == 3
    assert res.requires_human_review is True


def test_gemini_unavailable_fallback() -> None:
    q = _sample_mcq("A")
    res = CriticSolverAgent(api_key="", genai_client=None).verify_question(q)
    assert res.verification_status == "unavailable"
    assert res.agent_available is False
    assert res.requires_human_review is True
