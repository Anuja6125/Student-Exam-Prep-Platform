"""Optional non-mandatory Ollama REST client for ambiguous question structuring."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class OllamaClient:
    """Thin optional wrapper over local Ollama `/api/generate` (fails closed when disabled/absent)."""

    def __init__(
        self,
        enabled: bool | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        settings = get_settings()
        self.enabled = settings.ollama_enabled if enabled is None else enabled
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_model
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.ollama_timeout_seconds
        )
        self._availability_cached: bool | None = None

    def is_available(self) -> bool:
        """Return True only when Ollama is explicitly enabled and the configured model is ready."""
        if not self.enabled:
            return False
        if self._availability_cached is not None:
            return self._availability_cached
        try:
            with httpx.Client(timeout=2.0) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                if resp.status_code != 200:
                    self._availability_cached = False
                    return False
                data = resp.json()
                models = [str(m.get("name", "")) for m in (data.get("models") or [])]
                base_target = self.model.split(":")[0]
                self._availability_cached = any(
                    m == self.model or m.startswith(f"{base_target}:") or m == base_target
                    for m in models
                )
                return self._availability_cached
        except Exception as exc:
            logger.debug("Ollama probe failed cleanly (%s); continuing without Ollama.", exc)
            self._availability_cached = False
            return False

    def generate_json(self, prompt: str) -> dict[str, Any] | None:
        """Invoke local Ollama JSON mode when enabled and available; return None otherwise."""
        if not self.is_available():
            return None
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": prompt,
                        "stream": False,
                        "format": "json",
                        "options": {"temperature": 0.0},
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                raw_text = str(body.get("response") or "").strip()
                if not raw_text:
                    return None
                parsed = json.loads(raw_text)
                return parsed if isinstance(parsed, dict) else None
        except Exception as exc:
            logger.warning("Optional Ollama JSON generation failed: %s", exc)
            return None


def get_ollama_client() -> OllamaClient:
    """Return an OllamaClient configured from application settings."""
    return OllamaClient()
