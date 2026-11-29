"""Test suite for Critic Agent verification workflow with deterministic checks."""

import pytest
from types import SimpleNamespace
from app.ingestion.critic import CriticSolverAgent, IndependentSolveOutput, evaluate_safe_math_expression

class _MockGemini:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.models = self

    def generate_content(self, **kwargs):
        self.calls += 1
        item = self._responses[min(self.calls - 1, len(self._responses) - 1)]
        if isinstance(item, Exception):
            raise item
        return item

def test_case_1_valid_mcq_verified():
    """Case 1: Valid MCQ with matching independent answer passes verification."""
    q = {
        "question_id": "11111111-1111-4111-8111-111111111101",
        "question_type": "mcq_single",
        "content": {"stem": "What is the SI unit of force?"},
        "options": [
            {"label": "A", "text": "Newton"},
            {"label": "B", "text": "Joule"},
            {"label": "C", "text": "Watt"},
            {"label": "D", "text": "Pascal"},
        ],
        "answer": {"is_dropped": False, "correct_option_labels": ["A"]},
    }
    fake = _MockGemini([
        SimpleNamespace(parsed=IndependentSolveOutput(
            solvable=True,
            independent_answer="A",
            reasoning_summary="Newton is the SI unit of force.",
            confidence_score=0.99,
        ))
    ])
    res = CriticSolverAgent(api_key="mock", genai_client=fake).verify_question(q)
    assert res.verification_status == "verified"
    assert res.normalized_status == "verified"
    assert res.answers_match is True
    assert res.requires_human_review is False

def test_case_2_numerical_with_python_deterministic_math():
    """Case 2: Numerical question with verified arithmetic."""
    q = {
        "question_id": "22222222-2222-4222-8222-222222222201",
        "question_type": "numerical",
        "content": {"stem": "Calculate R_eq = 4 + (6 * 12) / (6 + 12)."},
        "options": [],
        "answer": {
            "is_dropped": False,
            "numerical": {"exact_value": 8.0, "min_value": 8.0, "max_value": 8.0},
        },
    }
    fake = _MockGemini([
        SimpleNamespace(parsed=IndependentSolveOutput(
            solvable=True,
            independent_answer="8",
            independent_numeric_value=8.0,
            python_check_expression="4 + (6 * 12) / (6 + 12)",
            reasoning_summary="Parallel circuit gives 4, plus 4 in series equals 8.",
            confidence_score=0.98,
        ))
    ])
    res = CriticSolverAgent(api_key="mock", genai_client=fake).verify_question(q)
    assert res.verification_status == "verified"
    assert res.normalized_status == "verified"
    assert res.deterministic_math_check_passed is True
    assert res.answers_match is True

def test_case_3_deliberately_incomplete_question_rejected():
    """Case 3: Incomplete question (missing stem or options) caught deterministically."""
    # 3a. Truncated stem rejected by deterministic pre-check
    q_short = {
        "question_id": "33333333-3333-4333-8333-333333333301",
        "question_type": "mcq_single",
        "content": {"stem": "Why?"},  # under 5 characters
        "options": [{"label": "A", "text": "Opt 1"}, {"label": "B", "text": "Opt 2"}],
        "answer": {"correct_option_labels": ["A"]},
    }
    res_short = CriticSolverAgent(api_key="mock").verify_question(q_short)
    assert res_short.verification_status == "incomplete"
    assert res_short.normalized_status == "rejected"
    assert "truncated question stem" in res_short.reasoning_summary

    # 3b. Missing options rejected by deterministic pre-check
    q_no_opts = {
        "question_id": "33333333-3333-4333-8333-333333333302",
        "question_type": "mcq_single",
        "content": {"stem": "What is the speed of light in vacuum?"},
        "options": [],  # Empty options for MCQ!
        "answer": {"correct_option_labels": ["A"]},
    }
    res_no_opts = CriticSolverAgent(api_key="mock").verify_question(q_no_opts)
    assert res_no_opts.verification_status == "incomplete"
    assert res_no_opts.normalized_status == "rejected"

def test_case_4_ambiguous_or_incorrect_answer_needs_review():
    """Case 4: Ambiguous question or extracted answer mismatch routes to needs_review."""
    # 4a. Ambiguous with multiple valid options
    q_ambig = {
        "question_id": "44444444-4444-4444-8444-444444444401",
        "question_type": "mcq_single",
        "content": {"stem": "Which of the following is an inert gas?"},
        "options": [
            {"label": "A", "text": "Helium"},
            {"label": "B", "text": "Argon"},
            {"label": "C", "text": "Oxygen"},
            {"label": "D", "text": "Nitrogen"},
        ],
        "answer": {"correct_option_labels": ["A"]},
    }
    fake_ambig = _MockGemini([
        SimpleNamespace(parsed=IndependentSolveOutput(
            solvable=True,
            is_ambiguous=True,
            independent_answer="A,B",
            reasoning_summary="Both Helium and Argon are inert noble gases.",
            identified_issues=["Multiple correct options for single-choice question."],
            confidence_score=0.90,
        ))
    ])
    res_ambig = CriticSolverAgent(api_key="mock", genai_client=fake_ambig).verify_question(q_ambig)
    assert res_ambig.verification_status == "ambiguous"
    assert res_ambig.normalized_status == "needs_review"
    assert res_ambig.requires_human_review is True

    # 4b. Answer mismatch (extracted 'B', Critic solves 'A')
    fake_mismatch = _MockGemini([
        SimpleNamespace(parsed=IndependentSolveOutput(
            solvable=True,
            independent_answer="A",
            reasoning_summary="Helium is inert.",
            confidence_score=0.95,
        ))
    ])
    q_mismatch = dict(q_ambig, answer={"correct_option_labels": ["C"]}) # extracted says Oxygen!
    res_mismatch = CriticSolverAgent(api_key="mock", genai_client=fake_mismatch).verify_question(q_mismatch)
    assert res_mismatch.verification_status == "answer_mismatch"
    assert res_mismatch.normalized_status == "needs_review"
    assert res_mismatch.requires_human_review is True
    assert res_mismatch.answers_match is False
