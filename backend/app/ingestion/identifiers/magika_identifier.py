"""Central file identification module powered by Google Magika."""

from functools import lru_cache
from pathlib import Path
from typing import BinaryIO

from magika import Magika

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.identifiers.schemas import (
    SUPPORTED_FILE_TYPES,
    FileIdentificationResult,
)

logger = get_logger(__name__)


def _sanitize_filename(filename: str | Path | None) -> str:
    """Return only the basename to avoid exposing filesystem paths."""
    if not filename:
        return "unnamed"
    name = Path(str(filename)).name.strip()
    return name if name else "unnamed"


class MagikaFileIdentifier:
    """Identifies actual file types from content bytes using Google Magika."""

    def __init__(
        self,
        max_file_size_bytes: int | None = None,
        supported_types: frozenset[str] = SUPPORTED_FILE_TYPES,
    ) -> None:
        settings = get_settings()
        self.max_file_size_bytes = (
            max_file_size_bytes
            if max_file_size_bytes is not None
            else settings.max_upload_file_size_bytes
        )
        self.supported_types = supported_types
        self._magika = Magika()

    def identify_bytes(
        self, content: bytes, filename: str = "unnamed"
    ) -> FileIdentificationResult:
        """Identify file type from raw bytes without trusting file extensions."""
        safe_name = _sanitize_filename(filename)

        if not isinstance(content, (bytes, bytearray)):
            return FileIdentificationResult(
                original_filename=safe_name,
                status="invalid",
                error="File content must be bytes.",
            )

        size = len(content)
        if size == 0:
            return FileIdentificationResult(
                original_filename=safe_name,
                status="invalid",
                error="File is empty (0 bytes).",
            )

        if size > self.max_file_size_bytes:
            return FileIdentificationResult(
                original_filename=safe_name,
                status="invalid",
                error=f"File exceeds maximum allowed size of {self.max_file_size_bytes} bytes.",
            )

        try:
            result = self._magika.identify_bytes(bytes(content))
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.exception("Magika identification failed for file '%s'", safe_name)
            return FileIdentificationResult(
                original_filename=safe_name,
                status="error",
                error=f"File identification failed: {exc.__class__.__name__}",
            )

        if not result.ok:
            return FileIdentificationResult(
                original_filename=safe_name,
                status="error",
                error=f"Magika returned non-ok status: {result.status}",
            )

        label = result.output.label
        mime_type = result.output.mime_type or None
        confidence = float(result.score) if result.score is not None else None
        is_supported = label in self.supported_types

        if not is_supported:
            return FileIdentificationResult(
                original_filename=safe_name,
                detected_file_type=label,
                mime_type=mime_type,
                confidence=confidence,
                is_supported=False,
                status="unsupported",
                error=f"Detected file type '{label}' is not supported.",
            )

        return FileIdentificationResult(
            original_filename=safe_name,
            detected_file_type=label,
            mime_type=mime_type,
            confidence=confidence,
            is_supported=True,
            status="identified",
            error=None,
        )

    def identify_file_object(
        self, file_obj: BinaryIO, filename: str = "unnamed"
    ) -> FileIdentificationResult:
        """Safely read up to max_file_size_bytes + 1 from a file-like object and identify."""
        safe_name = _sanitize_filename(filename)
        try:
            content = file_obj.read(self.max_file_size_bytes + 1)
        except Exception as exc:
            logger.warning("Failed to read uploaded file '%s': %s", safe_name, exc.__class__.__name__)
            return FileIdentificationResult(
                original_filename=safe_name,
                status="invalid",
                error="Unable to read file stream.",
            )
        return self.identify_bytes(content, filename=safe_name)

    def identify_path(self, file_path: str | Path) -> FileIdentificationResult:
        """Safely validate and identify a file on disk without leaking its full path."""
        path = Path(file_path)
        safe_name = _sanitize_filename(path)

        try:
            if not path.exists() or not path.is_file():
                return FileIdentificationResult(
                    original_filename=safe_name,
                    status="invalid",
                    error="File does not exist or is not a regular file.",
                )

            file_size = path.stat().st_size
            if file_size == 0:
                return FileIdentificationResult(
                    original_filename=safe_name,
                    status="invalid",
                    error="File is empty (0 bytes).",
                )
            if file_size > self.max_file_size_bytes:
                return FileIdentificationResult(
                    original_filename=safe_name,
                    status="invalid",
                    error=f"File exceeds maximum allowed size of {self.max_file_size_bytes} bytes.",
                )

            content = path.read_bytes()
        except OSError:
            return FileIdentificationResult(
                original_filename=safe_name,
                status="error",
                error="Unable to access file.",
            )

        return self.identify_bytes(content, filename=safe_name)


@lru_cache
def get_file_identifier() -> MagikaFileIdentifier:
    """Return a cached MagikaFileIdentifier instance (avoids reloading ONNX model)."""
    return MagikaFileIdentifier()
