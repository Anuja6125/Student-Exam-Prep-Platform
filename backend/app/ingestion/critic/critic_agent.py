"""Independent Critic/Solver Agent powered by Google Gemini + deterministic math checks."""

import json
from typing import Any, Literal

from pydantic import ValidationError

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.critic.math_verifier import evaluate_safe_math_expression
from app.ingestion.critic.schemas import (
    CriticVerificationResult,
    CriticVerificationStatus,
    IndependentSolveOutput,
)

logger = get_logger(__name__)

_SYSTEM_INSTRUCTION = (
    "You are the SEPP Independent Critic/Solver Agent. "
    "You are given an examination question WITHOUT its answer key. "
    "Independently solve the question from first principles, check for ambiguity, "
    "missing diagrams/passages, or flawed MCQ options, and return a JSON object matching "
    "IndependentSolveOutput. "
    "For mathematical calculations, also provide a pure arithmetic 'python_check_expression' "
    "(e.g., '(6 * 12) / (6 + 12) + 4') so Python can deterministically verify your arithmetic. "
    "If required information or a diagram is missing, set solvable=false and "
    "missing_context_or_diagram=true instead of guessing."
)


def _extract_supplied_answer(question: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    """Read the extracted answer from a question dict without mutating it."""
    ans = question.get("answer")
    if not isinstance(ans, dict) or ans.get("is_dropped"):
        return None, None
    labels = ans.get("correct_option_labels")
    if isinstance(labels, list) and labels:
        return ",".join(sorted(str(x).strip().upper() for x in labels)), None
    numerical = ans.get("numerical")
    if isinstance(numerical, dict):
        exact = numerical.get("exact_value")
        if exact is not None:
            return str(exact), numerical
        if numerical.get("min_value") is not None and numerical.get("max_value") is not None:
            return f"[{numerical['min_value']}, {numerical['max_value']}]", numerical
    return None, None


def _answers_are_equal(
    independent: IndependentSolveOutput,
    extracted_str: str | None,
    extracted_numerical: dict[str, Any] | None,
) -> bool | None:
    if extracted_str is None or independent.independent_answer is None:
        return None

    # Numerical range/exact comparison
    if extracted_numerical is not None:
        ind_val = independent.independent_numeric_value
        if ind_val is None:
            try:
                ind_val = float(independent.independent_answer.strip())
            except ValueError:
                return False
        min_v = extracted_numerical.get("min_value")
        max_v = extracted_numerical.get("max_value")
        exact_v = extracted_numerical.get("exact_value")
        if min_v is not None and max_v is not None:
            return (float(min_v) - 1e-4) <= ind_val <= (float(max_v) + 1e-4)
        if exact_v is not None:
            return abs(ind_val - float(exact_v)) <= 1e-4
        return False

    # Normalized label comparison (handles single or comma-separated multi-correct)
    norm_ind = ",".join(
        sorted(p.strip().upper() for p in independent.independent_answer.split(",") if p.strip())
    )
    return norm_ind == extracted_str


class CriticSolverAgent:
    """Independently solves and verifies transformed SEPP questions without mutating them."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        genai_client: Any | None = None,
        max_retries: int | None = None,
        min_confidence: float = 0.75,
        provider: Literal["local", "gemini", "disabled"] | None = None,
    ) -> None:
        settings = get_settings()
        self._api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model_name = model_name or settings.gemini_model
        self._client = genai_client
        self.max_retries = (
            max(0, max_retries)
            if max_retries is not None
            else max(0, settings.ingestion_max_retries)
        )
        self.min_confidence = min_confidence
        if provider is not None:
            self.provider = provider
        elif genai_client is not None or api_key is not None:
            self.provider = "gemini"
        else:
            self.provider = settings.critic_provider

    def is_available(self) -> bool:
        if self.provider in {"local", "disabled"}:
            return False
        return self._client is not None or bool(self._api_key and self._api_key.strip())

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def _build_blind_prompt(
        self, question: dict[str, Any], shared_context: dict[str, Any] | None = None
    ) -> str:
        """Build prompt containing ONLY question content—explicitly omitting answer & explanation."""
        blind_payload: dict[str, Any] = {
            "question_id": question.get("question_id"),
            "question_type": question.get("question_type"),
            "language": question.get("language"),
            "content": question.get("content"),
            "format_data": question.get("format_data"),
            "options": question.get("options"),
        }
        if shared_context is not None:
            blind_payload["shared_context"] = {
                "title": shared_context.get("title"),
                "body_markdown": shared_context.get("body_markdown"),
                "tables": shared_context.get("tables"),
            }
        return (
            f"{_SYSTEM_INSTRUCTION}\n\n"
            f"Question (Answer Key Stripped):\n{json.dumps(blind_payload, ensure_ascii=False)}"
        )

    def _parse_solve_output(self, response: Any) -> IndependentSolveOutput:
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, IndependentSolveOutput):
            return parsed
        if isinstance(parsed, dict):
            return IndependentSolveOutput.model_validate(parsed)
        raw_text = getattr(response, "text", None)
        if not raw_text:
            raise ValueError("Empty response from Gemini.")
        return IndependentSolveOutput.model_validate_json(raw_text)

    def verify_question(
        self,
        question: dict[str, Any],
        shared_context: dict[str, Any] | None = None,
    ) -> CriticVerificationResult:
        """Independently solve a question and compare against its extracted answer."""
        q_id = str(question.get("question_id") or "unknown")
        extracted_str, extracted_num = _extract_supplied_answer(question)

        if not self.is_available():
            return CriticVerificationResult(
                question_id=q_id,
                extracted_answer=extracted_str,
                verification_status="unavailable",
                reasoning_summary="Gemini API unavailable; independent verification not performed.",
                identified_issues=["Gemini API unavailable."],
                requires_human_review=True,
                attempts=0,
                agent_available=False,
            )

        prompt = self._build_blind_prompt(question, shared_context=shared_context)
        solve_output: IndependentSolveOutput | None = None
        last_error: str | None = None
        attempts = 0

        for attempt in range(1, self.max_retries + 2):
            attempts = attempt
            try:
                client = self._get_client()
                response = client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config={
                        "response_mime_type": "application/json",
                        "response_schema": IndependentSolveOutput,
                    },
                )
                solve_output = self._parse_solve_output(response)
                break
            except (ValueError, TypeError, ValidationError, Exception) as exc:
                last_error = f"{exc.__class__.__name__}: {exc}"
                logger.warning("Critic attempt %d failed for '%s': %s", attempt, q_id, last_error)

        if solve_output is None:
            return CriticVerificationResult(
                question_id=q_id,
                extracted_answer=extracted_str,
                verification_status="error",
                reasoning_summary="Critic failed to produce a valid structured verification.",
                identified_issues=[f"Failed after {attempts} attempt(s): {last_error}"],
                requires_human_review=True,
                attempts=attempts,
                agent_available=True,
            )

        issues = list(solve_output.identified_issues)

        # Deterministic Python math verification when expression is provided
        math_check_passed: bool | None = None
        if solve_output.python_check_expression:
            py_val = evaluate_safe_math_expression(solve_output.python_check_expression)
            if py_val is None:
                math_check_passed = False
                issues.append(
                    f"Could not deterministically evaluate expression: {solve_output.python_check_expression}"
                )
            elif solve_output.independent_numeric_value is not None:
                if abs(py_val - solve_output.independent_numeric_value) <= 1e-4:
                    math_check_passed = True
                else:
                    math_check_passed = False
                    issues.append(
                        f"Deterministic Python math check ({py_val}) disagrees with AI calculation "
                        f"({solve_output.independent_numeric_value})."
                    )

        answers_match = _answers_are_equal(solve_output, extracted_str, extracted_num)

        # Determine final status & human-review requirement
        status: CriticVerificationStatus
        requires_review = False

        if solve_output.missing_context_or_diagram or not solve_output.solvable:
            status = "incomplete"
            requires_review = True
        elif solve_output.is_ambiguous or not solve_output.options_plausible_and_distinct:
            status = "ambiguous"
            requires_review = True
        elif math_check_passed is False:
            status = "requires_human_review"
            requires_review = True
        elif answers_match is False:
            status = "answer_mismatch"
            requires_review = True
            issues.append(
                f"Independent answer ({solve_output.independent_answer}) != extracted answer ({extracted_str})."
            )
        elif answers_match is None:
            status = "requires_human_review"
            requires_review = True
            issues.append("No extracted answer available to compare against independent solution.")
        elif solve_output.confidence_score < self.min_confidence:
            status = "requires_human_review"
            requires_review = True
            issues.append(
                f"Confidence score ({solve_output.confidence_score}) below threshold ({self.min_confidence})."
            )
        else:
            status = "verified"
            requires_review = False

        return CriticVerificationResult(
            question_id=q_id,
            independent_answer=solve_output.independent_answer,
            extracted_answer=extracted_str,
            answers_match=answers_match,
            deterministic_math_check_passed=math_check_passed,
            verification_status=status,
            reasoning_summary=solve_output.reasoning_summary,
            identified_issues=list(dict.fromkeys(issues)),
            confidence_score=solve_output.confidence_score,
            requires_human_review=requires_review,
            attempts=attempts,
            agent_available=True,
        )
