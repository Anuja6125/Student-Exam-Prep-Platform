"""Stage 2: Reusable Diagram Extraction Service using PyMuPDF, S3, and QuestionAsset."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import time
from typing import Any
import uuid

from botocore.exceptions import ClientError
import fitz  # PyMuPDF
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.exam_data import QuestionAsset
from app.models.storage import StoredFile
from app.storage.s3 import get_s3_client

logger = get_logger(__name__)


@dataclass(frozen=True)
class DetectedVisualRegion:
    """A candidate visual region (raster or vector) detected on a PDF page."""

    x0: float
    y0: float
    x1: float
    y1: float
    extraction_method: str  # 'embedded_raster' | 'page_crop'
    ambiguous: bool = False


@dataclass(frozen=True)
class RenderedAsset:
    """Rendered PNG bytes and deterministic metadata ready for S3 + DB persistence."""

    question_id: uuid.UUID
    raw_file_id: uuid.UUID
    source_page_number: int
    role: str
    display_order: int
    extraction_method: str
    bbox: dict[str, Any]
    png_bytes: bytes
    sha256_checksum: str
    file_size_bytes: int
    width_px: int
    height_px: int
    s3_key: str
    ambiguous: bool = False


@dataclass
class ExtractionRunSummary:
    """Summary of a diagram extraction run."""

    dry_run: bool = True
    pages_processed: int = 0
    regions_detected: int = 0
    uploaded: int = 0
    skipped_idempotent: int = 0
    checksum_mismatches: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    db_created: int = 0


class DiagramExtractionService:
    """Extracts vector and raster diagrams from PDFs and persists StoredFile + QuestionAsset."""

    def __init__(
        self,
        s3_bucket: str = "exam-prep-datalake-c259b675",
        s3_boto_client: Any | None = None,
        dpi: int = 200,
        max_retries: int = 2,
    ) -> None:
        self.s3_bucket = s3_bucket
        self._s3 = s3_boto_client
        self.dpi = dpi
        self.max_retries = max_retries

    @property
    def s3(self) -> Any:
        if self._s3 is None:
            self._s3 = get_s3_client()._client
        return self._s3

    @staticmethod
    def open_pdf(pdf_path: Path) -> fitz.Document:
        """Open a PDF file using PyMuPDF."""
        return fitz.open(str(pdf_path))

    @staticmethod
    def get_page(doc: fitz.Document, source_page_number: int) -> fitz.Page:
        """Retrieve a 1-based page from a PyMuPDF Document."""
        if source_page_number < 1 or source_page_number > len(doc):
            raise IndexError(
                f"source_page_number {source_page_number} out of range (1..{len(doc)})"
            )
        return doc[source_page_number - 1]

    @staticmethod
    def locate_question_vertical_band(
        page: fitz.Page,
        stem_text: str,
        next_stem_text: str | None = None,
    ) -> tuple[float, float, bool]:
        """Locate vertical [y_start, y_end] band for a question on a page.

        Returns (y0, y1, ambiguous). Falls back to full page height with ambiguous=True
        if the stem anchor cannot be located cleanly.
        """
        page_rect = page.rect
        anchor = " ".join((stem_text or "").split())[:48]
        if not anchor:
            return page_rect.y0, page_rect.y1, True

        hits = page.search_for(anchor[:28])
        if not hits:
            return page_rect.y0, page_rect.y1, True

        y_start = max(page_rect.y0, hits[0].y0 - 4.0)
        y_end = page_rect.y1
        if next_stem_text:
            next_anchor = " ".join(next_stem_text.split())[:28]
            if next_anchor:
                next_hits = [h for h in page.search_for(next_anchor) if h.y0 > y_start + 5.0]
                if next_hits:
                    y_end = min(page_rect.y1, next_hits[0].y0 - 2.0)

        return y_start, y_end, False

    @staticmethod
    def detect_visual_regions(
        page: fitz.Page,
        y_min: float | None = None,
        y_max: float | None = None,
        ambiguous: bool = False,
    ) -> list[DetectedVisualRegion]:
        """Detect embedded raster images and vector drawing clusters within [y_min, y_max].

        Filters out full-page raster scans and page-sized border/layout vector frames
        using page-relative dimensions and area occupancy while preserving genuine diagrams.
        """
        rect = page.rect
        page_w = max(1.0, float(rect.width))
        page_h = max(1.0, float(rect.height))
        page_area = page_w * page_h

        band_y0 = rect.y0 if y_min is None else y_min
        band_y1 = rect.y1 if y_max is None else y_max
        regions: list[DetectedVisualRegion] = []

        # 1. Embedded raster images (exclude full-page / near-full-page scans)
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            for img_rect in page.get_image_rects(xref):
                if not (img_rect.y1 >= band_y0 and img_rect.y0 <= band_y1):
                    continue
                if img_rect.width < 12 or img_rect.height < 12:
                    continue
                clipped_y0 = max(band_y0, float(img_rect.y0))
                clipped_y1 = min(band_y1, float(img_rect.y1))
                w_ratio = float(img_rect.width) / page_w
                h_ratio = float(img_rect.height) / page_h
                area_ratio = (float(img_rect.width) * float(img_rect.height)) / page_area
                # Full-page or near-full-page raster scan (e.g. Assets #1-#4)
                if (w_ratio > 0.75 and h_ratio > 0.55) or area_ratio > 0.45:
                    continue
                regions.append(
                    DetectedVisualRegion(
                        x0=round(float(img_rect.x0), 2),
                        y0=round(clipped_y0, 2),
                        x1=round(float(img_rect.x1), 2),
                        y1=round(clipped_y1, 2),
                        extraction_method="embedded_raster",
                        ambiguous=ambiguous,
                    )
                )

        # 2. Vector graphics (exclude page-sized borders, full-width frames, and thin rules)
        drawings = page.get_drawings()
        vec_rects = []
        for d in drawings:
            r = d.get("rect")
            if not r or not (r.y1 >= band_y0 and r.y0 <= band_y1):
                continue
            if r.width < 8 and r.height < 8:
                continue
            # Exclude full-width/full-height page borders or background boxes (Assets #9-#12)
            if (r.width / page_w) > 0.80 or (r.height / page_h) > 0.70:
                continue
            if ((r.width * r.height) / page_area) > 0.45:
                continue
            vec_rects.append(r)

        if vec_rects:
            vx0 = min(r.x0 for r in vec_rects)
            vy0 = max(band_y0, min(r.y0 for r in vec_rects))
            vx1 = max(r.x1 for r in vec_rects)
            vy1 = min(band_y1, max(r.y1 for r in vec_rects))
            cw = vx1 - vx0
            ch = vy1 - vy0
            c_area_ratio = (cw * ch) / page_area
            if (
                cw >= 12
                and ch >= 12
                and (cw / page_w) <= 0.80
                and (ch / page_h) <= 0.70
                and c_area_ratio <= 0.45
            ):
                regions.append(
                    DetectedVisualRegion(
                        x0=round(float(vx0), 2),
                        y0=round(float(vy0), 2),
                        x1=round(float(vx1), 2),
                        y1=round(float(vy1), 2),
                        extraction_method="page_crop",
                        ambiguous=ambiguous,
                    )
                )

        return regions

    def render_region_to_png(
        self,
        page: fitz.Page,
        region: DetectedVisualRegion,
        *,
        question_id: uuid.UUID,
        raw_file_id: uuid.UUID,
        source_page_number: int,
        role: str = "stem",
        display_order: int = 1,
        dpi: int | None = None,
    ) -> RenderedAsset:
        """Render a validated bounding-box region to PNG and compute deterministic metadata."""
        use_dpi = dpi or self.dpi
        if use_dpi <= 0:
            raise ValueError("dpi must be positive")
        if region.x1 <= region.x0 or region.y1 <= region.y0:
            raise ValueError(f"Invalid bounding box: ({region.x0}, {region.y0}, {region.x1}, {region.y1})")

        clip = fitz.Rect(region.x0, region.y0, region.x1, region.y1)
        pix = page.get_pixmap(clip=clip, dpi=use_dpi)
        if pix.width <= 0 or pix.height <= 0:
            raise ValueError("Rendered crop is empty (0x0 pixels)")

        png_bytes = pix.tobytes("png")
        if not png_bytes:
            raise ValueError("Rendered PNG bytes are empty")

        sha256_hex = hashlib.sha256(png_bytes).hexdigest()
        s3_key = f"processed/assets/{raw_file_id}/p{source_page_number}_{sha256_hex[:16]}.png"

        return RenderedAsset(
            question_id=question_id,
            raw_file_id=raw_file_id,
            source_page_number=source_page_number,
            role=role,
            display_order=display_order,
            extraction_method=region.extraction_method,
            bbox={
                "x0": region.x0,
                "y0": region.y0,
                "x1": region.x1,
                "y1": region.y1,
                "dpi": use_dpi,
            },
            png_bytes=png_bytes,
            sha256_checksum=sha256_hex,
            file_size_bytes=len(png_bytes),
            width_px=pix.width,
            height_px=pix.height,
            s3_key=s3_key,
            ambiguous=region.ambiguous,
        )

    def _head_object_safe(self, key: str) -> dict[str, Any] | None:
        try:
            return self.s3.head_object(Bucket=self.s3_bucket, Key=key)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise

    def _upload_with_retry(self, asset: RenderedAsset) -> None:
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 2):
            try:
                self.s3.put_object(
                    Bucket=self.s3_bucket,
                    Key=asset.s3_key,
                    Body=asset.png_bytes,
                    ContentType="image/png",
                    Metadata={"sha256": asset.sha256_checksum},
                )
                return
            except Exception as exc:
                last_exc = exc
                if attempt <= self.max_retries:
                    time.sleep(0.1 * attempt)
        assert last_exc is not None
        raise last_exc

    def persist_assets(
        self,
        db: Session,
        assets: list[RenderedAsset],
        *,
        primary_source_id: uuid.UUID,
        dry_run: bool = True,
    ) -> ExtractionRunSummary:
        """Upload rendered PNGs to S3, verify, and idempotently persist StoredFile + QuestionAsset."""
        summary = ExtractionRunSummary(dry_run=dry_run, regions_detected=len(assets))
        if dry_run:
            return summary

        for asset in assets:
            try:
                existing_s3 = self._head_object_safe(asset.s3_key)
                if existing_s3 is not None:
                    remote_len = int(existing_s3.get("ContentLength", -1))
                    remote_sha = (existing_s3.get("Metadata") or {}).get("sha256")
                    if remote_len != asset.file_size_bytes or remote_sha != asset.sha256_checksum:
                        summary.checksum_mismatches.append(asset.s3_key)
                        continue
                    summary.skipped_idempotent += 1
                else:
                    self._upload_with_retry(asset)
                    verified = self._head_object_safe(asset.s3_key)
                    if verified is None:
                        raise RuntimeError(f"Post-upload head_object returned 404 for {asset.s3_key}")
                    r_len = int(verified.get("ContentLength", -1))
                    r_sha = (verified.get("Metadata") or {}).get("sha256")
                    if r_len != asset.file_size_bytes or r_sha != asset.sha256_checksum:
                        raise RuntimeError(f"Post-upload verification mismatch for {asset.s3_key}")
                    summary.uploaded += 1

                # Idempotent DB persistence
                sf = (
                    db.execute(select(StoredFile).where(StoredFile.s3_key == asset.s3_key))
                    .scalars()
                    .first()
                )
                if sf is None:
                    sf = StoredFile(
                        primary_source_id=primary_source_id,
                        s3_bucket=self.s3_bucket,
                        s3_key=asset.s3_key,
                        storage_layer="processed",
                        original_filename=Path(asset.s3_key).name,
                        mime_type="image/png",
                        file_extension="png",
                        file_size_bytes=asset.file_size_bytes,
                        sha256_checksum=asset.sha256_checksum,
                    )
                    db.add(sf)
                    db.flush()

                existing_qa = (
                    db.execute(
                        select(QuestionAsset).where(
                            QuestionAsset.question_id == asset.question_id,
                            QuestionAsset.stored_file_id == sf.file_id,
                            QuestionAsset.role == asset.role,
                            QuestionAsset.source_page_number == asset.source_page_number,
                        )
                    )
                    .scalars()
                    .first()
                )
                if existing_qa is None:
                    qa = QuestionAsset(
                        question_id=asset.question_id,
                        stored_file_id=sf.file_id,
                        role=asset.role,
                        display_order=asset.display_order,
                        source_page_number=asset.source_page_number,
                        bbox=asset.bbox,
                        extraction_method=asset.extraction_method,
                        verification_status="needs_review",
                    )
                    db.add(qa)
                    db.commit()
                    summary.db_created += 1
                else:
                    db.commit()
            except Exception as exc:
                db.rollback()
                logger.error("Diagram persistence failed for %s: %s", asset.s3_key, exc)
                summary.failed.append(f"{asset.s3_key}: {exc}")

        return summary
