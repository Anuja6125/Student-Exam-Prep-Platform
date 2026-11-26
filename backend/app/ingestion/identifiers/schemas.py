"""Standardized output schemas for file identification (separate from exam question schemas)."""

from typing import Literal

from pydantic import BaseModel, Field

IdentificationStatus = Literal["identified", "unsupported", "invalid", "error"]

# Magika content-type labels supported by SEPP ingestion workflows
SUPPORTED_FILE_TYPES: frozenset[str] = frozenset(
    {
        "pdf",
        "png",
        "jpeg",
        "zip",
        "docx",
        "doc",
        "xlsx",
        "xls",
        "pptx",
        "ppt",
        "html",
        "txt",
        "csv",
        "json",
    }
)


class FileIdentificationResult(BaseModel):
    """Standardized response returned by the central file identifier."""

    original_filename: str = Field(..., description="Sanitized basename of the file.")
    detected_file_type: str | None = Field(
        default=None, description="Magika detected content-type label (e.g., pdf, png, zip)."
    )
    mime_type: str | None = Field(
        default=None, description="Detected IANA MIME type, if available."
    )
    confidence: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Detection confidence score from Magika."
    )
    is_supported: bool = Field(
        default=False, description="Whether the detected type is supported by SEPP."
    )
    status: IdentificationStatus = Field(
        ..., description="Outcome: identified, unsupported, invalid, or error."
    )
    error: str | None = Field(
        default=None, description="Safe error description if identification failed or was rejected."
    )
