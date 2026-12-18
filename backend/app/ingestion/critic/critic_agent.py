"""Independent Critic/Solver Agent powered by deterministic validation + LLM reasoning."""

import json
import math
import random
import re
import time
from typing import Any, Callable, Literal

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

    # Normalized label comparison
    norm_ind = ",".join(
        sorted(p.strip().upper() for p in independent.independent_answer.split(",") if p.strip())
    )
    return norm_ind == extracted_str


def _classify_api_error(exc: Exception) -> Literal["rate_limit", "transient", "permanent"]:
    """Classify an LLM/API exception into rate_limit, transient, or permanent."""
    msg = f"{exc.__class__.__name__}: {exc}".lower()
    if "429" in msg or "resource_exhausted" in msg or "rate limit" in msg:
        return "rate_limit"
    if any(tok in msg for tok in ("503", "unavailable", "500", "502", "504", "timeout", "temporarily")):
        return "transient"
    return "permanent"


def _extract_retry_after_seconds(exc: Exception) -> float | None:
    """Extract retry-after delay in seconds from Gemini error text if present."""
    msg = str(exc)
    m = re.search(r"retry\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*s", msg, re.IGNORECASE)
    if m:
        return float(m.group(1))
    m2 = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
    if m2:
        return float(m2.group(1))
    return None


class CriticSolverAgent:
    """Independently solves and verifies questions using deterministic pre-checks and AI reasoning."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        genai_client: Any | None = None,
        max_retries: int | None = None,
        min_confidence: float = 0.75,
        provider: Literal["local", "gemini", "disabled"] | None = None,
        min_request_interval_seconds: float = 4.5,
        base_backoff_seconds: float = 2.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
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
        self.min_request_interval_seconds = max(0.0, float(min_request_interval_seconds))
        self.base_backoff_seconds = max(0.0, float(base_backoff_seconds))
        self._sleep_fn = sleep_fn
        self._clock_fn = clock_fn
        self._last_request_at: float | None = None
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

    def _deterministic_pre_check(
        self, question: dict[str, Any]
    ) -> tuple[bool, str, list[str]]:
        """Run deterministic integrity checks before invoking AI reasoning.
        
        Returns:
            (is_fatal_error, failure_reason, issues_list)
        """
        issues: list[str] = []
        stem = ""
        content = question.get("content")
        if isinstance(content, dict):
            stem = str(content.get("stem") or "").strip()
        elif isinstance(question.get("stem_markdown"), str):
            stem = question["stem_markdown"].strip()

        # 1. Stem completeness
        if not stem or len(stem) < 5:
            return True, "Empty or truncated question stem.", ["Question statement is missing or under 5 characters."]

        # 2. Options check for MCQs
        q_type = question.get("question_type") or "mcq_single"
        options = question.get("options") or []
        if "mcq" in q_type:
            if not isinstance(options, list) or len(options) < 2:
                return True, "MCQ lacks required answer options.", ["MCQ requires at least 2 options."]
            
            # Check for duplicate options
            seen_texts: set[str] = set()
            if len(options) < 4:
                issues.append(f"Incomplete MCQ options: expected 4, got {len(options)}.")
                return True, f"Incomplete MCQ options: expected 4, got {len(options)}.", issues
            for opt in options:
                opt_txt = re.sub(r"\s+", " ", str(opt.get("text") or "").strip().lower())
                if opt_txt and opt_txt in seen_texts:
                    issues.append(f"Duplicate option text detected: '{opt_txt}'.")
                    return True, f"Duplicate option text detected: '{opt_txt}'.", issues
                seen_texts.add(opt_txt)

        # 3. Check for explicitly referenced but missing diagrams
        if any(w in stem.lower() for w in ["given in figure", "as shown in the figure", "refer to diagram", "shown below:"]):
            format_data = question.get("format_data") or {}
            images = format_data.get("images") or []
            if not images and not question.get("has_latex"):
                issues.append("Question stem explicitly references a diagram/figure, but no images are attached.")

        return False, "", issues

    def _build_blind_prompt(
        self, question: dict[str, Any], shared_context: dict[str, Any] | None = None
    ) -> str:
        """Build prompt containing ONLY question content—explicitly omitting answer & explanation."""
        blind_payload: dict[str, Any] = {
            "question_id": question.get("question_id"),
            "question_type": question.get("question_type"),
            "language": question.get("language") or question.get("language_code"),
            "content": question.get("content") or {"stem": question.get("stem_markdown")},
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
            raise ValueError("Empty response from Critic.")
        return IndependentSolveOutput.model_validate_json(raw_text)

    def _deterministic_local_solve(self, question: dict[str, Any]) -> IndependentSolveOutput | None:
        """Deterministic solver for arithmetic and standard physics formulas without external LLM."""
        stem = question.get("stem_markdown") or ""
        if not stem and isinstance(question.get("content"), dict):
            stem = question["content"].get("stem") or ""

        options = question.get("options") or []
        stem_lower = stem.lower()

        # Pattern 1: Magnetic force F = I * L * B * sin(theta)
        if ("magnetic" in stem_lower or "lorentz" in stem_lower) and ("wire" in stem_lower or "conductor" in stem_lower):
            m_len = re.search(r"length\s*(?:of)?\s*([0-9.]+)\s*m\b", stem, re.IGNORECASE)
            m_curr = re.search(r"current\s*(?:of)?\s*([0-9.]+)\s*A\b", stem, re.IGNORECASE)
            m_b = re.search(r"([0-9.]+)\s*T\b", stem, re.IGNORECASE)
            if m_len and m_curr and m_b:
                L = float(m_len.group(1))
                I = float(m_curr.group(1))
                B = float(m_b.group(1))
                calc_val = round(I * L * B, 4)
                for opt in options:
                    opt_lbl = opt.get("label") or opt.get("option_label")
                    opt_txt = opt.get("text") or opt.get("option_text") or ""
                    m_val = re.search(r"([0-9.]+)", opt_txt)
                    if m_val and math.isclose(float(m_val.group(1)), calc_val, rel_tol=1e-3, abs_tol=1e-3):
                        return IndependentSolveOutput(
                            solvable=True,
                            independent_answer=str(opt_lbl).strip().upper(),
                            independent_numeric_value=calc_val,
                            python_check_expression=f"{I} * {L} * {B}",
                            reasoning_summary=f"Calculated magnetic force F = I * L * B = {I} * {L} * {B} = {calc_val} N.",
                            confidence_score=0.98,
                        )

        # Pattern 2: Ohm's law I = V / R
        if "resistor" in stem_lower and ("potential" in stem_lower or "voltage" in stem_lower or "ohm" in stem_lower):
            m_v = re.search(r"([0-9.]+)\s*V\b", stem, re.IGNORECASE)
            m_r = re.search(r"([0-9.]+)\s*ohms?\b", stem, re.IGNORECASE)
            if m_v and m_r:
                V = float(m_v.group(1))
                R = float(m_r.group(1))
                calc_val = round(V / R, 4)
                for opt in options:
                    opt_lbl = opt.get("label") or opt.get("option_label")
                    opt_txt = opt.get("text") or opt.get("option_text") or ""
                    m_val = re.search(r"([0-9.]+)", opt_txt)
                    if m_val and math.isclose(float(m_val.group(1)), calc_val, rel_tol=1e-3, abs_tol=1e-3):
                        return IndependentSolveOutput(
                            solvable=True,
                            independent_answer=str(opt_lbl).strip().upper(),
                            independent_numeric_value=calc_val,
                            python_check_expression=f"{V} / {R}",
                            reasoning_summary=f"Calculated current I = V / R = {V} / {R} = {calc_val} A.",
                            confidence_score=0.98,
                        )

        return None

    def verify_question(
        self,
        question: dict[str, Any],
        shared_context: dict[str, Any] | None = None,
        *,
        image_bytes: bytes | None = None,
        image_mime_type: str = "image/png",
    ) -> CriticVerificationResult:
        """Independently solve a question and compare against its extracted answer."""
        q_id = str(question.get("question_id") or "unknown")
        extracted_str, extracted_num = _extract_supplied_answer(question)

        # 1. Deterministic Pre-Check (completeness, options, missing references)
        is_fatal, fatal_reason, pre_issues = self._deterministic_pre_check(question)
        if is_fatal:
            return CriticVerificationResult(
                question_id=q_id,
                extracted_answer=extracted_str,
                verification_status="incomplete",
                normalized_status="rejected",
                reasoning_summary=f"Deterministic pre-check rejected question: {fatal_reason}",
                identified_issues=pre_issues,
                requires_human_review=True,
                attempts=0,
                agent_available=True,
            )

        # 2. Check Agent Availability or Local Deterministic Solver
        solve_output: IndependentSolveOutput | None = None
        if not self.is_available():
            if self.provider == "local":
                local_solve = self._deterministic_local_solve(question)
                if local_solve is not None:
                    solve_output = local_solve
                else:
                    return CriticVerificationResult(
                        question_id=q_id,
                        extracted_answer=extracted_str,
                        verification_status="unavailable",
                        normalized_status="needs_review",
                        reasoning_summary="Critic LLM unavailable and problem exceeds deterministic local patterns; routed to needs_review.",
                        identified_issues=pre_issues + ["Critic LLM unavailable."],
                        requires_human_review=True,
                        attempts=0,
                        agent_available=False,
                    )
            else:
                return CriticVerificationResult(
                    question_id=q_id,
                    extracted_answer=extracted_str,
                    verification_status="unavailable",
                    normalized_status="needs_review",
                    reasoning_summary="Critic LLM unavailable; deterministic pre-checks passed, routed to needs_review.",
                    identified_issues=pre_issues + ["Critic LLM unavailable."],
                    requires_human_review=True,
                    attempts=0,
                    agent_available=False,
                )

        prompt = self._build_blind_prompt(question, shared_context=shared_context)
        contents: Any = prompt
        if image_bytes is not None:
            from google.genai import types

            contents = [
                f"{prompt}\n\n[MULTIMODAL QUESTION IMAGE ATTACHED: Inspect all diagrams, graphs, tables, and options shown in the image.]",
                types.Part.from_bytes(data=image_bytes, mime_type=image_mime_type),
            ]
        last_error: str | None = None
        last_error_category: str = "permanent"
        attempts = 0

        if solve_output is None:
            for attempt in range(1, self.max_retries + 2):
                attempts = attempt
                if self.min_request_interval_seconds > 0 and self._last_request_at is not None:
                    elapsed = self._clock_fn() - self._last_request_at
                    if elapsed < self.min_request_interval_seconds:
                        self._sleep_fn(self.min_request_interval_seconds - elapsed)
                self._last_request_at = self._clock_fn()
                try:
                    from app.ingestion.quota_manager import get_quota_manager
                    get_quota_manager().check_and_consume(1)
                    client = self._get_client()
                    response = client.models.generate_content(
                        model=self.model_name,
                        contents=contents,
                        config={
                            "response_mime_type": "application/json",
                            "response_schema": IndependentSolveOutput,
                        },
                    )
                    solve_output = self._parse_solve_output(response)
                    break
                except (ValueError, TypeError, ValidationError, Exception) as exc:
                    last_error = f"{exc.__class__.__name__}: {exc}"
                    last_error_category = _classify_api_error(exc)
                    logger.warning(
                        "Critic attempt %d failed for '%s' (%s): %s",
                        attempt,
                        q_id,
                        last_error_category,
                        last_error,
                    )
                    if last_error_category == "permanent" or attempt > self.max_retries:
                        break
                    retry_after = _extract_retry_after_seconds(exc) or 0.0
                    backoff = max(retry_after, self.base_backoff_seconds * (2 ** (attempt - 1)))
                    jitter = random.uniform(0.0, 0.5)
                    self._sleep_fn(backoff + jitter)

        if solve_output is None:
            return CriticVerificationResult(
                question_id=q_id,
                extracted_answer=extracted_str,
                verification_status="error",
                normalized_status="needs_review",
                reasoning_summary="Critic failed to produce a valid structured verification.",
                identified_issues=pre_issues
                + [
                    f"error_category:{last_error_category}",
                    f"Failed after {attempts} attempt(s): {last_error}",
                ],
                requires_human_review=True,
                attempts=attempts,
                agent_available=True,
            )

        issues = pre_issues + list(solve_output.identified_issues)

        # 3. Deterministic Python Math Check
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
                        f"Deterministic Python math check ({py_val}) disagrees with calculation "
                        f"({solve_output.independent_numeric_value})."
                    )

        answers_match = _answers_are_equal(solve_output, extracted_str, extracted_num)

        # 4. Map to Standard 3-Way Outcomes (verified, needs_review, rejected)
        status: CriticVerificationStatus
        normalized: Literal["verified", "needs_review", "rejected"]
        requires_review = False

        if solve_output.missing_context_or_diagram or not solve_output.solvable:
            status = "incomplete"
            normalized = "needs_review"
            requires_review = True
        elif solve_output.is_ambiguous or not solve_output.options_plausible_and_distinct:
            status = "ambiguous"
            normalized = "needs_review"
            requires_review = True
        elif math_check_passed is False:
            status = "requires_human_review"
            normalized = "needs_review"
            requires_review = True
        elif answers_match is False:
            status = "answer_mismatch"
            normalized = "needs_review"
            requires_review = True
            issues.append(
                f"Independent answer ({solve_output.independent_answer}) != extracted answer ({extracted_str})."
            )
        elif answers_match is None:
            status = "requires_human_review"
            normalized = "needs_review"
            requires_review = True
            issues.append("No extracted answer available to compare against independent solution.")
        elif solve_output.confidence_score < self.min_confidence:
            status = "requires_human_review"
            normalized = "needs_review"
            requires_review = True
            issues.append(
                f"Confidence score ({solve_output.confidence_score}) below threshold ({self.min_confidence})."
            )
        else:
            status = "verified"
            normalized = "verified"
            requires_review = False

        return CriticVerificationResult(
            question_id=q_id,
            independent_answer=solve_output.independent_answer,
            extracted_answer=extracted_str,
            answers_match=answers_match,
            deterministic_math_check_passed=math_check_passed,
            verification_status=status,
            normalized_status=normalized,
            reasoning_summary=solve_output.reasoning_summary,
            identified_issues=list(dict.fromkeys(issues)),
            confidence_score=solve_output.confidence_score,
            requires_human_review=requires_review,
            attempts=attempts,
            agent_available=True,
        )
