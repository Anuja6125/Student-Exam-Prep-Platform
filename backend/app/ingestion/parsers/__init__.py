"""Document parsers package (Docling PDF extraction + PaddleOCR)."""

from app.ingestion.parsers.docling_parser import DoclingPDFParser, get_pdf_parser
from app.ingestion.parsers.ocr_schemas import (
    HybridPDFExtractionResult,
    OCRExtractionResult,
    OCRPageResult,
    OCRTextBlock,
)
from app.ingestion.parsers.paddle_ocr_parser import (
    SUPPORTED_OCR_LANGUAGES,
    PaddleOCRParser,
    get_ocr_parser,
    parse_pdf_with_ocr_fallback,
)
from app.ingestion.parsers.pymupdf_parser import (
    PyMuPDFDocumentResult,
    PyMuPDFImageItem,
    PyMuPDFPageResult,
    PyMuPDFParser,
    PyMuPDFTextBlock,
)
from app.ingestion.parsers.schemas import (
    BoundingBox,
    ExtractedImageMetadata,
    ExtractedMathItem,
    ExtractedTable,
    PageExtractionInfo,
    PDFExtractionResult,
)

__all__ = [
    "BoundingBox",
    "DoclingPDFParser",
    "ExtractedImageMetadata",
    "ExtractedMathItem",
    "ExtractedTable",
    "HybridPDFExtractionResult",
    "OCRExtractionResult",
    "OCRPageResult",
    "OCRTextBlock",
    "PDFExtractionResult",
    "PaddleOCRParser",
    "PageExtractionInfo",
    "PyMuPDFDocumentResult",
    "PyMuPDFImageItem",
    "PyMuPDFPageResult",
    "PyMuPDFParser",
    "PyMuPDFTextBlock",
    "SUPPORTED_OCR_LANGUAGES",
    "get_ocr_parser",
    "get_pdf_parser",
    "parse_pdf_with_ocr_fallback",
]
