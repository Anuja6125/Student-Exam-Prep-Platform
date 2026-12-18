"""Unit tests for CriticSolverAgent rate limiting, backoff retries, and error classification."""

from __future__ import annotations

import json
from types import SimpleNamespace

from app.ingestion.critic.critic_agent import (
    CriticSolverAgent,
    _classify_api_error,
    _extract_retry_after_seconds,
)


def _sample_question(qid: str = "q-1") -> dict:
    return {
        "question_id": qid,
        "question_type": "mcq_single",
        "content": {"stem": "What is 2 + 2?"},
        "options": [
            {"label": "A", "text": "3"},
            {"label": "B", "text": "4"},
            {"label": "C", "text": "5"},
            {"label": "D", "text": "6"},
        ],
        "answer": {"is_dropped": False, "correct_option_labels": ["B"]},
        "taxonomy": {"subject": "Mathematics"},
    }


def _valid_solve_response() -> SimpleNamespace:
    payload = {
        "solvable": True,
        "missing_context_or_diagram": False,
        "ambiguous": False,
        "independent_answer": "B",
        "independent_numeric_value": None,
        "python_check_expression": "2 + 2",
        "reasoning_summary": "2 + 2 = 4, which is option B.",
        "confidence_score": 0.98,
        "identified_issues": [],
    }
    return SimpleNamespace(text=json.dumps(payload))


def test_error_classification_and_retry_after_parsing():
    e429 = RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 12.5s.")
    e503 = RuntimeError("503 UNAVAILABLE: temporary spike")
    eperm = ValueError("Invalid schema")

    assert _classify_api_error(e429) == "rate_limit"
    assert _classify_api_error(e503) == "transient"
    assert _classify_api_error(eperm) == "permanent"
    assert _extract_retry_after_seconds(e429) == 12.5
    assert _extract_retry_after_seconds(e503) is None


def test_rate_limiting_enforces_minimum_interval():
    sleeps: list[float] = []
    now = [100.0]

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        now[0] += sec

    class FakeModels:
        def generate_content(self, **_kwargs):
            return _valid_solve_response()

    agent = CriticSolverAgent(
        genai_client=SimpleNamespace(models=FakeModels()),
        min_request_interval_seconds=4.5,
        sleep_fn=fake_sleep,
        clock_fn=fake_clock,
    )
    r1 = agent.verify_question(_sample_question("q-1"))
    now[0] += 1.0  # only 1.0s elapsed before 2nd request
    r2 = agent.verify_question(_sample_question("q-2"))

    assert r1.verification_status == "verified"
    assert r2.verification_status == "verified"
    assert len(sleeps) == 1
    assert abs(sleeps[0] - 3.5) < 1e-6


def test_429_and_503_retry_with_backoff_and_bounded_attempts():
    sleeps: list[float] = []
    calls = [0]

    class FlakyModels:
        def generate_content(self, **_kwargs):
            calls[0] += 1
            if calls[0] == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 6s.")
            if calls[0] == 2:
                raise RuntimeError("503 UNAVAILABLE")
            return _valid_solve_response()

    agent = CriticSolverAgent(
        genai_client=SimpleNamespace(models=FlakyModels()),
        max_retries=2,
        min_request_interval_seconds=0.0,
        base_backoff_seconds=2.0,
        sleep_fn=sleeps.append,
        clock_fn=lambda: 0.0,
    )
    res = agent.verify_question(_sample_question("q-flaky"))
    assert res.verification_status == "verified"
    assert res.attempts == 3
    assert len(sleeps) == 2
    assert sleeps[0] >= 6.0  # respected retry-after 6s


def test_permanent_error_does_not_retry_and_never_promotes():
    calls = [0]

    class BrokenModels:
        def generate_content(self, **_kwargs):
            calls[0] += 1
            raise ValueError("400 Bad Request: invalid argument")

    agent = CriticSolverAgent(
        genai_client=SimpleNamespace(models=BrokenModels()),
        max_retries=3,
        min_request_interval_seconds=0.0,
        sleep_fn=lambda _s: None,
        clock_fn=lambda: 0.0,
    )
    res = agent.verify_question(_sample_question("q-perm"))
    assert calls[0] == 1  # did not waste retries
    assert res.verification_status == "error"
    assert res.normalized_status == "needs_review"
    assert "error_category:permanent" in res.identified_issues


def test_deterministic_pre_check_catches_missing_and_duplicate_options():
    agent = CriticSolverAgent(
        genai_client=SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_kw: _valid_solve_response())),
        min_request_interval_seconds=0.0,
    )
    q_missing_opt = _sample_question("q-missing")
    q_missing_opt["options"] = q_missing_opt["options"][:3]
    res_missing = agent.verify_question(q_missing_opt)
    assert res_missing.verification_status in {"incomplete", "requires_human_review"}

    q_dup_opt = _sample_question("q-dup")
    q_dup_opt["options"][1]["text"] = q_dup_opt["options"][0]["text"]
    res_dup = agent.verify_question(q_dup_opt)
    assert res_dup.verification_status in {"incomplete", "requires_human_review"}
