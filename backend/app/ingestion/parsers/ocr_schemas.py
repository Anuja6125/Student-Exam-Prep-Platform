"""Standardized generic OCR extraction schemas (separate from SEPP question JSON)."""

from typing import Literal

from pydantic import BaseModel, Field

from app.ingestion.parsers.schemas import BoundingBox, PDFExtractionResult

OCRStatus = Literal["success", "partial", "empty", "invalid", "error"]


class OCRTextBlock(BaseModel):
    """Single detected text region with spatial coordinates and confidence."""

    text: str
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    bbox: BoundingBox | None = None
    polygon: list[list[float]] = Field(default_factory=list)


class OCRPageResult(BaseModel):
    """Page-level or image-level OCR output."""

    page_number: int = Field(..., ge=1)
    source_type: Literal["image", "scanned_pdf_page"] = "image"
    extraction_source: Literal["paddleocr"] = "paddleocr"
    extracted_text: str = ""
    blocks: list[OCRTextBlock] = Field(default_factory=list)
    average_confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class OCRExtractionResult(BaseModel):
    """Standardized generic output returned by PaddleOCRParser."""

    original_filename: str
    parser_name: str = "paddleocr"
    parser_version: str = "unknown"
    language: str = "en"
    page_count: int = 0
    extracted_text: str = ""
    pages: list[OCRPageResult] = Field(default_factory=list)
    status: OCRStatus
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class HybridPDFExtractionResult(BaseModel):
    """Combined Docling + PaddleOCR output preserving both sources distinctly."""

    original_filename: str
    docling_result: PDFExtractionResult
    ocr_result: OCRExtractionResult | None = None
    ocr_pages_processed: list[int] = Field(default_factory=list)
    status: Literal["success", "partial", "invalid", "error"]
