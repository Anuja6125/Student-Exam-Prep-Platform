"""AI Ingestion Agent powered by Google Gemini (assessment & strategy recommendation only)."""

import json
from typing import Any

from pydantic import ValidationError

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.agents.schemas import PERMITTED_ACTIONS, AgentRecommendation
from app.ingestion.dispatcher.schemas import DispatchedResourceResult

logger = get_logger(__name__)

_SYSTEM_INSTRUCTION = (
    "You are the SEPP AI Ingestion Assessment Agent. "
    "Evaluate the completeness of generic extracted document metadata and text snippets. "
    "Do NOT generate exam questions, do NOT verify answers, and do NOT invent actions. "
    "Choose recommended_action strictly from: accept, ocr_flagged_pages, ocr_all_pages, "
    "ocr_with_language, flag_for_human_review."
)


class AIIngestionAgent:
    """Assesses extraction completeness and recommends permitted deterministic reprocessing."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        genai_client: Any | None = None,
    ) -> None:
        settings = get_settings()
        self._api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model_name = model_name or settings.gemini_model
        self._client = genai_client

    def is_available(self) -> bool:
        """Return True only when a Gemini client or API key is configured."""
        return self._client is not None or bool(self._api_key and self._api_key.strip())

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def _build_prompt(self, result: DispatchedResourceResult, attempt: int) -> str:
        snippet = result.extracted_text[:1500]
        summary = {
            "attempt": attempt,
            "source_kind": result.source_kind,
            "original_source": result.original_source,
            "route_taken": result.route_taken,
            "detected_file_type": result.detected_file_type,
            "status": result.status,
            "page_count": result.page_count,
            "pages_requiring_ocr": result.pages_requiring_ocr,
            "ocr_pages_processed": result.ocr_pages_processed,
            "extracted_char_count": len(result.extracted_text),
            "warnings": result.warnings,
            "errors": result.errors,
            "text_preview": snippet,
        }
        return (
            f"{_SYSTEM_INSTRUCTION}\n\n"
            f"Extraction Summary (JSON):\n{json.dumps(summary, ensure_ascii=False)}"
        )

    def validate_recommendation(self, raw_payload: dict[str, Any] | str) -> AgentRecommendation:
        """Strictly validate raw Gemini output against permitted actions and Pydantic schema."""
        try:
            data = json.loads(raw_payload) if isinstance(raw_payload, str) else raw_payload
            if not isinstance(data, dict):
                raise ValueError("Agent response must be a JSON object.")
            action = data.get("recommended_action")
            if action not in PERMITTED_ACTIONS:
                raise ValueError(f"Unpermitted agent action: {action!r}")
            return AgentRecommendation.model_validate(data)
        except (ValueError, TypeError, ValidationError) as exc:
            logger.warning("Rejected invalid AI Ingestion Agent recommendation: %s", exc)
            return AgentRecommendation(
                is_complete=False,
                quality_assessment="Invalid or unpermitted AI recommendation rejected.",
                recommended_action="flag_for_human_review",
                unresolved_issues=[f"Invalid agent recommendation rejected: {exc}"],
            )

    def assess(self, result: DispatchedResourceResult, attempt: int = 1) -> AgentRecommendation:
        """Request a structured extraction quality assessment from Google Gemini."""
        if not self.is_available():
            raise RuntimeError("Gemini API is not configured.")

        client = self._get_client()
        prompt = self._build_prompt(result, attempt=attempt)

        response = client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": AgentRecommendation,
            },
        )

        # Support both parsed Pydantic object and raw text JSON from SDK/mocks
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, AgentRecommendation):
            return parsed
        if isinstance(parsed, dict):
            return self.validate_recommendation(parsed)

        raw_text = getattr(response, "text", None)
        if raw_text is None:
            return self.validate_recommendation({})
        return self.validate_recommendation(raw_text)
