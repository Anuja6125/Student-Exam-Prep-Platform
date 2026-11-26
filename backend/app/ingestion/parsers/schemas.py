"""Standardized generic extraction schemas for PDF parsing (separate from SEPP question JSON)."""

from typing import Literal

from pydantic import BaseModel, Field

ParseStatus = Literal["success", "partial_needs_ocr", "needs_ocr", "invalid", "error"]


class BoundingBox(BaseModel):
    """Normalized or page-coordinate bounding box for layout elements."""

    left: float
    top: float
    right: float
    bottom: float


class ExtractedTable(BaseModel):
    """Structured table extracted from a PDF page."""

    table_index: int
    page_number: int | None = None
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    markdown: str = ""
    bbox: BoundingBox | None = None


class ExtractedMathItem(BaseModel):
    """Mathematical expression or formula detected in the document."""

    page_number: int | None = None
    expression: str
    format: Literal["latex", "raw_text"] = "raw_text"
    bbox: BoundingBox | None = None


class ExtractedImageMetadata(BaseModel):
    """Metadata and position of an image/figure detected in the PDF (no binary blobs)."""

    image_index: int
    page_number: int | None = None
    caption: str | None = None
    bbox: BoundingBox | None = None


class PageExtractionInfo(BaseModel):
    """Page-level extraction summary and OCR requirement flag."""

    page_number: int
    width: float | None = None
    height: float | None = None
    text: str = ""
    character_count: int = 0
    table_count: int = 0
    image_count: int = 0
    needs_ocr: bool = False
    ocr_reason: str | None = None


class PDFExtractionResult(BaseModel):
    """Standardized generic extraction output returned by DoclingPDFParser."""

    original_filename: str
    parser_name: str = "docling"
    parser_version: str = "unknown"
    page_count: int = 0
    extracted_text: str = ""
    tables: list[ExtractedTable] = Field(default_factory=list)
    math_expressions: list[ExtractedMathItem] = Field(default_factory=list)
    images: list[ExtractedImageMetadata] = Field(default_factory=list)
    pages: list[PageExtractionInfo] = Field(default_factory=list)
    pages_requiring_ocr: list[int] = Field(default_factory=list)
    status: ParseStatus
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
