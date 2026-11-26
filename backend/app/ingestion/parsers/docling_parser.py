"""PDF document extraction engine powered by Docling."""

from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version as pkg_version
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO

from docling.datamodel.base_models import DocumentStream, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.identifiers import get_file_identifier
from app.ingestion.parsers.schemas import (
    BoundingBox,
    ExtractedImageMetadata,
    ExtractedMathItem,
    ExtractedTable,
    PageExtractionInfo,
    PDFExtractionResult,
)

logger = get_logger(__name__)

# Minimum digital characters on a page before flagging it as scanned / needing OCR
DEFAULT_MIN_DIGITAL_CHARS_PER_PAGE = 20


def _sanitize_filename(filename: str | Path | None) -> str:
    if not filename:
        return "unnamed.pdf"
    name = Path(str(filename)).name.strip()
    return name if name else "unnamed.pdf"


def _get_docling_version() -> str:
    try:
        return pkg_version("docling")
    except PackageNotFoundError:
        return "unknown"


def _extract_bbox(prov_item: Any) -> BoundingBox | None:
    bbox = getattr(prov_item, "bbox", None)
    if bbox is None:
        return None
    try:
        return BoundingBox(
            left=float(bbox.l),
            top=float(bbox.t),
            right=float(bbox.r),
            bottom=float(bbox.b),
        )
    except (AttributeError, TypeError, ValueError):
        return None


def _get_first_prov(item: Any) -> tuple[int | None, BoundingBox | None]:
    prov = getattr(item, "prov", None)
    if not prov:
        return None, None
    first = prov[0]
    page_no = getattr(first, "page_no", None)
    return (int(page_no) if page_no is not None else None), _extract_bbox(first)


class DoclingPDFParser:
    """Extracts text, tables, math, layout, and image metadata from digital PDFs using Docling.

    OCR is intentionally disabled in Phase 7; pages with insufficient extractable digital
    text are explicitly flagged with `needs_ocr=True` for Phase 8 (PaddleOCR).
    """

    def __init__(
        self,
        min_chars_per_page: int = DEFAULT_MIN_DIGITAL_CHARS_PER_PAGE,
        max_file_size_bytes: int | None = None,
    ) -> None:
        settings = get_settings()
        self.min_chars_per_page = min_chars_per_page
        self.max_file_size_bytes = (
            max_file_size_bytes
            if max_file_size_bytes is not None
            else settings.max_upload_file_size_bytes
        )
        self.parser_version = _get_docling_version()

        pdf_options = PdfPipelineOptions(
            do_ocr=False,
            do_table_structure=True,
        )
        self._converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options)
            }
        )

    def parse_bytes(
        self, content: bytes, filename: str = "unnamed.pdf"
    ) -> PDFExtractionResult:
        """Validate and parse PDF bytes into a standardized generic extraction response."""
        safe_name = _sanitize_filename(filename)

        if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
            return PDFExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                status="invalid",
                errors=["PDF content is empty (0 bytes)."],
            )

        if len(content) > self.max_file_size_bytes:
            return PDFExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                status="invalid",
                errors=[
                    f"PDF exceeds maximum allowed size of {self.max_file_size_bytes} bytes."
                ],
            )

        # Reuse Phase 6 Google Magika identifier to verify actual PDF bytes
        id_result = get_file_identifier().identify_bytes(bytes(content), filename=safe_name)
        if id_result.status != "identified" or id_result.detected_file_type != "pdf":
            return PDFExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                status="invalid",
                errors=[
                    f"File is not a valid PDF (detected: {id_result.detected_file_type or id_result.status})."
                ],
            )

        try:
            stream = DocumentStream(name=safe_name, stream=BytesIO(bytes(content)))
            conv_result = self._converter.convert(stream)
            doc = conv_result.document
        except Exception as exc:
            logger.warning("Docling failed to parse '%s': %s", safe_name, exc.__class__.__name__)
            return PDFExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                status="invalid",
                errors=[f"Failed to parse PDF document: {exc.__class__.__name__}"],
            )

        return self._build_extraction_result(doc=doc, filename=safe_name)

    def parse_file_object(
        self, file_obj: BinaryIO, filename: str = "unnamed.pdf"
    ) -> PDFExtractionResult:
        """Safely read a PDF stream up to max_file_size_bytes + 1 and parse."""
        safe_name = _sanitize_filename(filename)
        try:
            content = file_obj.read(self.max_file_size_bytes + 1)
        except Exception:
            return PDFExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                status="invalid",
                errors=["Unable to read PDF stream."],
            )
        return self.parse_bytes(content, filename=safe_name)

    def parse_path(self, file_path: str | Path) -> PDFExtractionResult:
        """Safely read a PDF from disk and parse without exposing full paths."""
        path = Path(file_path)
        safe_name = _sanitize_filename(path)
        try:
            if not path.exists() or not path.is_file():
                return PDFExtractionResult(
                    original_filename=safe_name,
                    parser_version=self.parser_version,
                    status="invalid",
                    errors=["File does not exist or is not a regular file."],
                )
            if path.stat().st_size > self.max_file_size_bytes:
                return PDFExtractionResult(
                    original_filename=safe_name,
                    parser_version=self.parser_version,
                    status="invalid",
                    errors=[
                        f"PDF exceeds maximum allowed size of {self.max_file_size_bytes} bytes."
                    ],
                )
            content = path.read_bytes()
        except OSError:
            return PDFExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                status="error",
                errors=["Unable to access PDF file."],
            )
        return self.parse_bytes(content, filename=safe_name)

    def _build_extraction_result(self, doc: Any, filename: str) -> PDFExtractionResult:
        warnings: list[str] = []

        # 1. Full ordered document markdown
        try:
            extracted_text = (doc.export_to_markdown() or "").strip()
        except Exception:
            extracted_text = ""
            warnings.append("Failed to export full document markdown.")

        # 2. Initialize page map preserving page numbers and dimensions
        raw_pages = getattr(doc, "pages", {}) or {}
        page_numbers = sorted(int(p) for p in raw_pages.keys())
        page_texts: dict[int, list[str]] = {p: [] for p in page_numbers}
        page_table_counts: dict[int, int] = {p: 0 for p in page_numbers}
        page_image_counts: dict[int, int] = {p: 0 for p in page_numbers}

        # 3. Extract text items & formula/math items in reading order
        math_expressions: list[ExtractedMathItem] = []
        for text_item in getattr(doc, "texts", []) or []:
            text_val = (getattr(text_item, "text", "") or "").strip()
            page_no, bbox = _get_first_prov(text_item)
            if page_no is not None:
                page_texts.setdefault(page_no, []).append(text_val)
            label_str = str(getattr(text_item, "label", "")).lower()
            if "formula" in label_str and text_val:
                math_expressions.append(
                    ExtractedMathItem(
                        page_number=page_no,
                        expression=text_val,
                        format="latex" if ("\\" in text_val or "$" in text_val) else "raw_text",
                        bbox=bbox,
                    )
                )

        # 4. Extract structured tables
        tables: list[ExtractedTable] = []
        for idx, table_item in enumerate(getattr(doc, "tables", []) or []):
            page_no, bbox = _get_first_prov(table_item)
            if page_no is not None:
                page_table_counts[page_no] = page_table_counts.get(page_no, 0) + 1

            headers: list[str] = []
            rows: list[list[str]] = []
            md = ""
            try:
                md = table_item.export_to_markdown(doc=doc) or ""
            except TypeError:
                try:
                    md = table_item.export_to_markdown() or ""
                except Exception:
                    md = ""
            except Exception:
                md = ""

            try:
                df = table_item.export_to_dataframe(doc=doc)
                headers = [str(c) for c in df.columns.tolist()]
                rows = [[str(v) for v in row] for row in df.values.tolist()]
            except Exception:
                pass

            tables.append(
                ExtractedTable(
                    table_index=idx,
                    page_number=page_no,
                    headers=headers,
                    rows=rows,
                    markdown=md.strip(),
                    bbox=bbox,
                )
            )

        # 5. Extract image/picture metadata (positions only, no binary blobs)
        images: list[ExtractedImageMetadata] = []
        for idx, pic_item in enumerate(getattr(doc, "pictures", []) or []):
            page_no, bbox = _get_first_prov(pic_item)
            if page_no is not None:
                page_image_counts[page_no] = page_image_counts.get(page_no, 0) + 1
            caption = None
            try:
                caption = pic_item.caption_text(doc=doc) or None
            except Exception:
                caption = None
            images.append(
                ExtractedImageMetadata(
                    image_index=idx,
                    page_number=page_no,
                    caption=caption,
                    bbox=bbox,
                )
            )

        # 6. Build page-level summaries and flag pages requiring OCR
        all_page_nums = sorted(set(page_numbers) | set(page_texts.keys()))
        pages: list[PageExtractionInfo] = []
        pages_requiring_ocr: list[int] = []

        for p_no in all_page_nums:
            p_obj = raw_pages.get(p_no)
            p_size = getattr(p_obj, "size", None)
            width = float(p_size.width) if p_size and getattr(p_size, "width", None) else None
            height = float(p_size.height) if p_size and getattr(p_size, "height", None) else None

            p_text = "\n".join(t for t in page_texts.get(p_no, []) if t).strip()
            char_count = len(p_text)
            img_count = page_image_counts.get(p_no, 0)
            tbl_count = page_table_counts.get(p_no, 0)

            needs_ocr = char_count < self.min_chars_per_page and tbl_count == 0
            ocr_reason = None
            if needs_ocr:
                pages_requiring_ocr.append(p_no)
                if char_count == 0 and img_count > 0:
                    ocr_reason = "Image-only page with no extractable digital text."
                elif char_count == 0:
                    ocr_reason = "No extractable digital text found on page."
                else:
                    ocr_reason = (
                        f"Insufficient digital text ({char_count} chars < {self.min_chars_per_page} threshold)."
                    )

            pages.append(
                PageExtractionInfo(
                    page_number=p_no,
                    width=width,
                    height=height,
                    text=p_text,
                    character_count=char_count,
                    table_count=tbl_count,
                    image_count=img_count,
                    needs_ocr=needs_ocr,
                    ocr_reason=ocr_reason,
                )
            )

        page_count = len(pages)
        if page_count == 0:
            return PDFExtractionResult(
                original_filename=filename,
                parser_version=self.parser_version,
                page_count=0,
                status="invalid",
                errors=["PDF contains no readable pages."],
            )

        if len(pages_requiring_ocr) == page_count:
            status = "needs_ocr"
            warnings.append(
                "All pages lack sufficient extractable digital text and require OCR (Phase 8)."
            )
        elif pages_requiring_ocr:
            status = "partial_needs_ocr"
            warnings.append(
                f"Pages {pages_requiring_ocr} require OCR (Phase 8); digital pages were extracted."
            )
        else:
            status = "success"

        return PDFExtractionResult(
            original_filename=filename,
            parser_version=self.parser_version,
            page_count=page_count,
            extracted_text=extracted_text,
            tables=tables,
            math_expressions=math_expressions,
            images=images,
            pages=pages,
            pages_requiring_ocr=pages_requiring_ocr,
            status=status,
            warnings=warnings,
            errors=[],
        )


@lru_cache
def get_pdf_parser() -> DoclingPDFParser:
    """Return a cached DoclingPDFParser instance."""
    return DoclingPDFParser()
