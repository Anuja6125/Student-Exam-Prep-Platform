"""OCR extraction engine powered by PaddleOCR with selective Docling fallback."""

from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version as pkg_version
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, UnidentifiedImageError

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.identifiers import get_file_identifier
from app.ingestion.parsers.docling_parser import get_pdf_parser
from app.ingestion.parsers.ocr_schemas import (
    HybridPDFExtractionResult,
    OCRExtractionResult,
    OCRPageResult,
    OCRTextBlock,
)
from app.ingestion.parsers.schemas import BoundingBox

logger = get_logger(__name__)

# Mapping of ISO language codes to PaddleOCR supported language identifiers
SUPPORTED_OCR_LANGUAGES: dict[str, str] = {
    "en": "en",
    "hi": "hi",
    "mr": "mr",
    "ta": "ta",
    "kn": "kn",
    "te": "te",
    "devanagari": "devanagari",
    "latin": "latin",
}


def _sanitize_filename(filename: str | Path | None) -> str:
    if not filename:
        return "unnamed"
    name = Path(str(filename)).name.strip()
    return name if name else "unnamed"


def _get_paddleocr_version() -> str:
    try:
        return pkg_version("paddleocr")
    except PackageNotFoundError:
        return "unknown"


def _polygon_to_bbox(poly: list[list[float]]) -> BoundingBox | None:
    if not poly:
        return None
    try:
        xs = [float(pt[0]) for pt in poly]
        ys = [float(pt[1]) for pt in poly]
        return BoundingBox(left=min(xs), top=min(ys), right=max(xs), bottom=max(ys))
    except (IndexError, TypeError, ValueError):
        return None


def _extract_blocks_from_predict_output(predict_output: Any) -> list[OCRTextBlock]:
    """Parse PaddleOCR v3 predict() output into reading-order OCRTextBlock objects."""
    blocks: list[OCRTextBlock] = []
    if not predict_output:
        return blocks

    for res in predict_output:
        # PaddleOCR v3 returns dict-like OCRResult objects
        if isinstance(res, dict):
            texts = res.get("rec_texts") or []
            scores = res.get("rec_scores") or []
            polys = res.get("dt_polys") if res.get("dt_polys") is not None else (res.get("rec_polys") or [])
        else:
            texts = getattr(res, "rec_texts", None) or []
            scores = getattr(res, "rec_scores", None) or []
            polys = getattr(res, "dt_polys", None)
            if polys is None:
                polys = getattr(res, "rec_polys", None) or []

        for idx, raw_text in enumerate(texts):
            text = str(raw_text).strip()
            if not text:
                continue

            conf: float | None = None
            if idx < len(scores) and scores[idx] is not None:
                conf = max(0.0, min(1.0, float(scores[idx])))

            poly_list: list[list[float]] = []
            if idx < len(polys) and polys[idx] is not None:
                raw_poly = polys[idx]
                if hasattr(raw_poly, "tolist"):
                    raw_poly = raw_poly.tolist()
                poly_list = [[float(p[0]), float(p[1])] for p in raw_poly]

            bbox = _polygon_to_bbox(poly_list)
            blocks.append(
                OCRTextBlock(
                    text=text,
                    confidence=conf,
                    bbox=bbox,
                    polygon=poly_list,
                )
            )

    # Sort top-to-bottom, then left-to-right to preserve reading order
    blocks.sort(key=lambda b: (b.bbox.top if b.bbox else 0.0, b.bbox.left if b.bbox else 0.0))
    return blocks


class PaddleOCRParser:
    """Dedicated OCR parser powered by PaddleOCR for images and scanned PDF pages."""

    def __init__(
        self,
        language: str = "en",
        max_file_size_bytes: int | None = None,
    ) -> None:
        settings = get_settings()
        self.language = SUPPORTED_OCR_LANGUAGES.get(language.lower(), "en")
        self.max_file_size_bytes = (
            max_file_size_bytes
            if max_file_size_bytes is not None
            else settings.max_upload_file_size_bytes
        )
        self.parser_version = _get_paddleocr_version()
        self._engine: Any = None

    def _get_engine(self) -> Any:
        """Lazily initialize PaddleOCR engine so model loading happens only when needed."""
        if self._engine is None:
            from paddleocr import PaddleOCR

            self._engine = PaddleOCR(
                lang=self.language,
                enable_mkldnn=False,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
        return self._engine

    def _run_ocr_on_pil_image(
        self,
        pil_image: Image.Image,
        page_number: int,
        source_type: Literal["image", "scanned_pdf_page"],
    ) -> OCRPageResult:
        rgb_image = pil_image.convert("RGB")
        img_array = np.array(rgb_image)
        engine = self._get_engine()
        predict_output = engine.predict(img_array)
        blocks = _extract_blocks_from_predict_output(predict_output)

        extracted_text = "\n".join(b.text for b in blocks).strip()
        confs = [b.confidence for b in blocks if b.confidence is not None]
        avg_conf = round(sum(confs) / len(confs), 4) if confs else None

        return OCRPageResult(
            page_number=page_number,
            source_type=source_type,
            extracted_text=extracted_text,
            blocks=blocks,
            average_confidence=avg_conf,
        )

    def ocr_image_bytes(
        self,
        content: bytes,
        filename: str = "unnamed.png",
        page_number: int = 1,
        source_type: Literal["image", "scanned_pdf_page"] = "image",
    ) -> OCRExtractionResult:
        """Validate and run PaddleOCR on PNG/JPG/JPEG image bytes."""
        safe_name = _sanitize_filename(filename)

        if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
            return OCRExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                language=self.language,
                status="invalid",
                errors=["Image content is empty (0 bytes)."],
            )

        if len(content) > self.max_file_size_bytes:
            return OCRExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                language=self.language,
                status="invalid",
                errors=[
                    f"Image exceeds maximum allowed size of {self.max_file_size_bytes} bytes."
                ],
            )

        id_result = get_file_identifier().identify_bytes(bytes(content), filename=safe_name)
        if id_result.detected_file_type not in {"png", "jpeg"}:
            return OCRExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                language=self.language,
                status="invalid",
                errors=[
                    f"Unsupported image format for OCR (detected: {id_result.detected_file_type or id_result.status})."
                ],
            )

        try:
            with Image.open(BytesIO(bytes(content))) as img:
                img.load()
                page_res = self._run_ocr_on_pil_image(
                    pil_image=img,
                    page_number=page_number,
                    source_type=source_type,
                )
        except (UnidentifiedImageError, OSError) as exc:
            return OCRExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                language=self.language,
                status="invalid",
                errors=[f"Corrupted or unreadable image: {exc.__class__.__name__}"],
            )
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.exception("PaddleOCR failed on image '%s'", safe_name)
            return OCRExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                language=self.language,
                status="error",
                errors=[f"OCR execution failed: {exc.__class__.__name__}"],
            )

        warnings: list[str] = []
        if not page_res.extracted_text:
            warnings.append("No text was recognized in the image.")
            status: Literal["success", "empty"] = "empty"
        else:
            status = "success"

        return OCRExtractionResult(
            original_filename=safe_name,
            parser_version=self.parser_version,
            language=self.language,
            page_count=1,
            extracted_text=page_res.extracted_text,
            pages=[page_res],
            status=status,
            warnings=warnings,
            errors=[],
        )

    def ocr_image_path(self, file_path: str | Path) -> OCRExtractionResult:
        """Safely read an image file from disk and run OCR without leaking full paths."""
        path = Path(file_path)
        safe_name = _sanitize_filename(path)
        try:
            if not path.exists() or not path.is_file():
                return OCRExtractionResult(
                    original_filename=safe_name,
                    parser_version=self.parser_version,
                    language=self.language,
                    status="invalid",
                    errors=["File does not exist or is not a regular file."],
                )
            content = path.read_bytes()
        except OSError:
            return OCRExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                language=self.language,
                status="error",
                errors=["Unable to access image file."],
            )
        return self.ocr_image_bytes(content, filename=safe_name)

    def ocr_pdf_pages(
        self,
        pdf_bytes: bytes,
        page_numbers: list[int] | None = None,
        filename: str = "unnamed.pdf",
        dpi: int = 200,
    ) -> OCRExtractionResult:
        """Render selected (or all) PDF pages to images and run PaddleOCR."""
        safe_name = _sanitize_filename(filename)

        if not isinstance(pdf_bytes, (bytes, bytearray)) or len(pdf_bytes) == 0:
            return OCRExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                language=self.language,
                status="invalid",
                errors=["PDF content is empty (0 bytes)."],
            )

        scale = dpi / 72.0
        pages: list[OCRPageResult] = []
        warnings: list[str] = []

        try:
            pdf = pdfium.PdfDocument(bytes(pdf_bytes))
            total_pages = len(pdf)
            target_pages = (
                sorted(set(page_numbers))
                if page_numbers is not None
                else list(range(1, total_pages + 1))
            )

            for p_no in target_pages:
                if p_no < 1 or p_no > total_pages:
                    warnings.append(f"Requested page {p_no} is out of range (1..{total_pages}).")
                    continue
                page = pdf[p_no - 1]
                bitmap = page.render(scale=scale)
                pil_img = bitmap.to_pil()
                page_res = self._run_ocr_on_pil_image(
                    pil_image=pil_img,
                    page_number=p_no,
                    source_type="scanned_pdf_page",
                )
                pages.append(page_res)
            pdf.close()
        except Exception as exc:
            return OCRExtractionResult(
                original_filename=safe_name,
                parser_version=self.parser_version,
                language=self.language,
                status="invalid",
                errors=[f"Failed to render PDF for OCR: {exc.__class__.__name__}"],
            )

        full_text = "\n\n".join(p.extracted_text for p in pages if p.extracted_text).strip()
        if not pages:
            status: Literal["success", "partial", "empty"] = "empty"
        elif not full_text:
            warnings.append("No text was recognized on the scanned PDF pages.")
            status = "empty"
        elif any(not p.extracted_text for p in pages):
            status = "partial"
        else:
            status = "success"

        return OCRExtractionResult(
            original_filename=safe_name,
            parser_version=self.parser_version,
            language=self.language,
            page_count=len(pages),
            extracted_text=full_text,
            pages=pages,
            status=status,
            warnings=warnings,
            errors=[],
        )


@lru_cache(maxsize=4)
def get_ocr_parser(language: str = "en") -> PaddleOCRParser:
    """Return a cached PaddleOCRParser instance per language."""
    return PaddleOCRParser(language=language)


def parse_pdf_with_ocr_fallback(
    pdf_bytes: bytes,
    filename: str = "unnamed.pdf",
    language: str = "en",
) -> HybridPDFExtractionResult:
    """Run Docling first and send ONLY pages flagged `needs_ocr` to PaddleOCR.

    Docling's original extraction output is preserved untouched, and OCR output is
    returned separately in `ocr_result` so both sources remain distinguishable.
    """
    safe_name = _sanitize_filename(filename)
    docling_result = get_pdf_parser().parse_bytes(pdf_bytes, filename=safe_name)

    if docling_result.status in {"invalid", "error"}:
        return HybridPDFExtractionResult(
            original_filename=safe_name,
            docling_result=docling_result,
            ocr_result=None,
            ocr_pages_processed=[],
            status=docling_result.status,
        )

    if not docling_result.pages_requiring_ocr:
        return HybridPDFExtractionResult(
            original_filename=safe_name,
            docling_result=docling_result,
            ocr_result=None,
            ocr_pages_processed=[],
            status="success",
        )

    ocr_parser = get_ocr_parser(language=language)
    ocr_result = ocr_parser.ocr_pdf_pages(
        pdf_bytes=pdf_bytes,
        page_numbers=docling_result.pages_requiring_ocr,
        filename=safe_name,
    )

    overall_status: Literal["success", "partial", "error"] = (
        "success" if ocr_result.status == "success" else "partial"
    )
    return HybridPDFExtractionResult(
        original_filename=safe_name,
        docling_result=docling_result,
        ocr_result=ocr_result,
        ocr_pages_processed=list(docling_result.pages_requiring_ocr),
        status=overall_status,
    )
