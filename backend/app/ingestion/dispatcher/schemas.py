"""Standardized generic schemas for the Deterministic Parser Dispatcher."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

DispatchRoute = Literal[
    "docling_pdf",
    "paddleocr_pdf",
    "hybrid_pdf",
    "paddleocr_image",
    "zip_collector",
    "website_collector",
    "youtube_collector",
    "unsupported",
    "invalid",
]

DispatchStatus = Literal[
    "success",
    "partial",
    "empty",
    "unsupported",
    "invalid",
    "error",
]


class DispatchedResourceResult(BaseModel):
    """Standardized generic extraction output returned by ParserDispatcher."""

    source_kind: Literal["file", "url"]
    original_source: str
    content_sha256: str | None = None
    route_taken: DispatchRoute
    detected_file_type: str | None = None
    mime_type: str | None = None
    extracted_text: str = ""
    page_count: int = 0
    pages_requiring_ocr: list[int] = Field(default_factory=list)
    ocr_pages_processed: list[int] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    child_results: list[DispatchedResourceResult] = Field(default_factory=list)
    status: DispatchStatus
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


DispatchedResourceResult.model_rebuild()
