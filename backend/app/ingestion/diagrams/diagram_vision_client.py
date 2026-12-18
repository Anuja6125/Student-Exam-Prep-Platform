"""Model-independent Vision client and Gemini Vision implementation."""

from __future__ import annotations

from abc import ABC, abstractmethod
import json
import random
import time
from typing import Any, Callable

from pydantic import ValidationError

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.critic.critic_agent import (
    _classify_api_error,
    _extract_retry_after_seconds,
)
from app.ingestion.diagrams.schemas import VisionPageAnalysis

logger = get_logger(__name__)

_VISION_SYSTEM_PROMPT = (
    "You are a technical diagram detector for Indian exam papers (JEE Main / NEET UG). "
    "Given a rendered exam page image and the list of question_id + stem_markdown on that page, "
    "identify ONLY questions that contain a visual element (diagrams, graphs, circuits, geometry figures, "
    "chemical structures, or image-based answer options). "
    "For each visual question, return ONE bounding box [x0, y0, x1, y1] (normalized 0..1) that covers the "
    "ENTIRE question block: question number, complete question text, all diagrams/labels, and ALL options A/B/C/D, "
    "excluding the answer key and solution/explanation. "
    "Do NOT flag text-only questions, page borders, headers, footers, or watermarks."
)


class BaseDiagramVisionClient(ABC):
    """Abstract interface for Vision-Language diagram detection."""

    @abstractmethod
    def analyze_page(
        self,
        image_bytes: bytes,
        questions: list[dict[str, str]],
        *,
        mime_type: str = "image/png",
    ) -> VisionPageAnalysis:
        """Inspect a page/image and return validated diagram detections."""


class GeminiDiagramVisionClient(BaseDiagramVisionClient):
    """Gemini Vision implementation using google-genai with rate limiting and backoff."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        genai_client: Any | None = None,
        max_retries: int | None = None,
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
        self.min_request_interval_seconds = max(0.0, float(min_request_interval_seconds))
        self.base_backoff_seconds = max(0.0, float(base_backoff_seconds))
        self._sleep_fn = sleep_fn
        self._clock_fn = clock_fn
        self._last_request_at: float | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def analyze_page(
        self,
        image_bytes: bytes,
        questions: list[dict[str, str]],
        *,
        mime_type: str = "image/png",
    ) -> VisionPageAnalysis:
        from google.genai import types

        prompt_text = (
            f"{_VISION_SYSTEM_PROMPT}\n\n"
            f"Questions on this page:\n{json.dumps(questions, ensure_ascii=False)}"
        )
        image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 2):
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
                    contents=[prompt_text, image_part],
                    config={
                        "response_mime_type": "application/json",
                        "response_schema": VisionPageAnalysis,
                    },
                )
                raw_text = getattr(response, "text", None) or ""
                return VisionPageAnalysis.model_validate_json(raw_text)
            except (ValueError, TypeError, ValidationError, Exception) as exc:
                last_exc = exc
                cat = _classify_api_error(exc)
                logger.warning("DiagramVision attempt %d failed (%s): %s", attempt, cat, exc)
                if cat == "permanent" or attempt > self.max_retries:
                    break
                retry_after = _extract_retry_after_seconds(exc) or 0.0
                backoff = max(retry_after, self.base_backoff_seconds * (2 ** (attempt - 1)))
                self._sleep_fn(backoff + random.uniform(0.0, 0.5))

        raise RuntimeError(f"DiagramVisionClient failed: {last_exc}")
