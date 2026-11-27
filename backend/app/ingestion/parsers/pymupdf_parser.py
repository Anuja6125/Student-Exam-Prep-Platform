"""PyMuPDF-powered PDF page analyzer, spatial text extractor, image extractor, and renderer."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re
from typing import Literal

import pymupdf

from app.core.logging import get_logger

logger = get_logger(__name__)

# Suppress noisy MuPDF stderr warnings on mildly damaged downloaded PDFs
pymupdf.TOOLS.mupdf_display_errors(False)

PageCategory = Literal["native_text", "nta_embedded_images", "needs_ocr"]

_NTA_META_KEYWORDS = (
    "question type",
    "question id",
    "question number",
    "option 1 id",
    "topic name:",
    "itemcode:",
    "answer given by candidate",
    "sub-section id",
)


@dataclass(frozen=True)
class PyMuPDFTextBlock:
    """Positioned text block extracted from a PDF page."""

    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass(frozen=True)
class PyMuPDFImageItem:
    """Embedded image located on a PDF page with spatial coordinates and digest."""

    xref: int
    x0: float
    y0: float
    x1: float
    y1: float
    width: int
    height: int
    sha256: str
    ext: str
    image_bytes: bytes = field(repr=False)


@dataclass
class PyMuPDFPageResult:
    """Structured analysis and content for a single PDF page."""

    page_number: int
    width: float
    height: float
    sorted_text: str
    blocks: list[PyMuPDFTextBlock]
    images: list[PyMuPDFImageItem]
    category: PageCategory


@dataclass
class PyMuPDFDocumentResult:
    """Full PyMuPDF extraction and page-level analysis of a PDF document."""

    filename: str
    sha256: str
    page_count: int
    pages: list[PyMuPDFPageResult]
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _is_decorative_or_watermark(
    img_info: dict,
    page_width: float,
    page_height: float,
) -> bool:
    """Filter full-page background watermarks, thin divider lines, and tiny spacer icons."""
    w = int(img_info.get("width") or 0)
    h = int(img_info.get("height") or 0)
    if w < 12 or h < 12:
        return True

    bbox = img_info.get("bbox") or (0.0, 0.0, 0.0, 0.0)
    bw = max(0.0, float(bbox[2]) - float(bbox[0]))
    bh = max(0.0, float(bbox[3]) - float(bbox[1]))
    if bw < 6.0 or bh < 6.0:
        return True

    # Careers360 tilted/stretched background watermark strips & NTA large square overlays
    if page_width > 0 and page_height > 0:
        width_ratio = bw / page_width
        height_ratio = bh / page_height
        if width_ratio > 0.85 and height_ratio > 0.55 and (w * h < 400_000):
            return True
        if width_ratio > 0.90 and height_ratio > 0.12 and w > 1200 and h < 220:
            return True
        # Repeating center Careers360 watermark square (e.g. 407x146 drawn at ~391x391)
        if 350 <= w <= 450 and 120 <= h <= 170 and bw > 300 and bh > 300:
            return True
    return False


class PyMuPDFParser:
    """Deterministic PyMuPDF extractor providing coordinate-sorted text and image slots."""

    def parse_path(
        self,
        pdf_path: str | Path,
        extract_images: bool = True,
        max_pages: int | None = None,
    ) -> PyMuPDFDocumentResult:
        """Analyze a PDF on disk safely page by page."""
        path = Path(pdf_path)
        if not path.exists() or not path.is_file():
            return PyMuPDFDocumentResult(
                filename=path.name,
                sha256="",
                page_count=0,
                pages=[],
                errors=[f"PDF file not found: {path}"],
            )

        raw_bytes = path.read_bytes()
        file_sha = hashlib.sha256(raw_bytes).hexdigest()
        return self.parse_bytes(
            pdf_bytes=raw_bytes,
            filename=path.name,
            sha256=file_sha,
            extract_images=extract_images,
            max_pages=max_pages,
        )

    def parse_bytes(
        self,
        pdf_bytes: bytes,
        filename: str = "unnamed.pdf",
        sha256: str | None = None,
        extract_images: bool = True,
        max_pages: int | None = None,
    ) -> PyMuPDFDocumentResult:
        """Parse PDF bytes using PyMuPDF reading-order sort and embedded image extraction."""
        file_sha = sha256 or hashlib.sha256(pdf_bytes).hexdigest()
        pages: list[PyMuPDFPageResult] = []
        warnings: list[str] = []
        errors: list[str] = []
        xref_cache: dict[int, tuple[bytes, str, str]] = {}

        try:
            doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        except Exception as exc:
            return PyMuPDFDocumentResult(
                filename=filename,
                sha256=file_sha,
                page_count=0,
                pages=[],
                errors=[f"PyMuPDF failed to open PDF: {exc.__class__.__name__}: {exc}"],
            )

        try:
            total_pages = len(doc)
            for page_idx in range(total_pages):
                if max_pages is not None and page_idx >= max_pages:
                    break
                try:
                    page = doc[page_idx]
                    rect = page.rect
                    sorted_text = page.get_text("text", sort=True) or ""

                    raw_blocks = page.get_text("blocks") or []
                    blocks = [
                        PyMuPDFTextBlock(
                            x0=float(b[0]),
                            y0=float(b[1]),
                            x1=float(b[2]),
                            y1=float(b[3]),
                            text=str(b[4]),
                        )
                        for b in raw_blocks
                        if len(b) >= 5 and int(b[6] if len(b) > 6 else 0) == 0 and str(b[4]).strip()
                    ]
                    blocks.sort(key=lambda blk: (round(blk.y0, 1), round(blk.x0, 1)))

                    page_images: list[PyMuPDFImageItem] = []
                    img_infos = page.get_image_info(xrefs=True) or []
                    if extract_images:
                        for info in img_infos:
                            xref = int(info.get("xref") or 0)
                            if xref <= 0 or _is_decorative_or_watermark(info, rect.width, rect.height):
                                continue
                            if xref not in xref_cache:
                                try:
                                    extracted = doc.extract_image(xref)
                                    img_bytes = extracted.get("image") or b""
                                    ext = str(extracted.get("ext") or "png").lower()
                                    if not img_bytes:
                                        continue
                                    xref_cache[xref] = (
                                        img_bytes,
                                        hashlib.sha256(img_bytes).hexdigest(),
                                        ext,
                                    )
                                except Exception:
                                    continue
                            img_bytes, img_sha, ext = xref_cache[xref]
                            bbox = info.get("bbox") or (0.0, 0.0, 0.0, 0.0)
                            page_images.append(
                                PyMuPDFImageItem(
                                    xref=xref,
                                    x0=float(bbox[0]),
                                    y0=float(bbox[1]),
                                    x1=float(bbox[2]),
                                    y1=float(bbox[3]),
                                    width=int(info.get("width") or 0),
                                    height=int(info.get("height") or 0),
                                    sha256=img_sha,
                                    ext=ext,
                                    image_bytes=img_bytes,
                                )
                            )
                        page_images.sort(key=lambda im: (round(im.y0, 1), round(im.x0, 1)))

                    stripped_len = len(sorted_text.strip())
                    lower_text = sorted_text.lower()
                    has_nta_meta = any(k in lower_text for k in _NTA_META_KEYWORDS)
                    has_nta_slots = stripped_len < 1200 and bool(
                        re.search(r"(?:^|\n)\s*Q[:\.]?\s*\d{1,3}\b", sorted_text)
                        and (re.search(r"\bOptions\b", sorted_text, re.I) or len(page_images) >= 3)
                    )
                    if stripped_len < 40 and (page_images or img_infos or stripped_len == 0):
                        cat: PageCategory = "needs_ocr"
                    elif (has_nta_meta or has_nta_slots) and (page_images or img_infos):
                        cat = "nta_embedded_images"
                    else:
                        cat = "native_text"

                    pages.append(
                        PyMuPDFPageResult(
                            page_number=page_idx + 1,
                            width=float(rect.width),
                            height=float(rect.height),
                            sorted_text=sorted_text,
                            blocks=blocks,
                            images=page_images,
                            category=cat,
                        )
                    )
                except Exception as exc:
                    warnings.append(f"Skipped unreadable page {page_idx + 1}: {exc.__class__.__name__}")
        finally:
            doc.close()

        return PyMuPDFDocumentResult(
            filename=filename,
            sha256=file_sha,
            page_count=len(pages),
            pages=pages,
            warnings=warnings,
            errors=errors,
        )

    def render_page_png(
        self,
        pdf_path: str | Path,
        page_number: int,
        dpi: int = 150,
    ) -> bytes | None:
        """Render a 1-indexed PDF page to PNG bytes via PyMuPDF."""
        try:
            doc = pymupdf.open(pdf_path)
            try:
                if page_number < 1 or page_number > len(doc):
                    return None
                pix = doc[page_number - 1].get_pixmap(dpi=dpi)
                return pix.tobytes("png")
            finally:
                doc.close()
        except Exception as exc:
            logger.warning("Failed to render page %d of %s: %s", page_number, pdf_path, exc)
            return None
