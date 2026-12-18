"""Diagram Detection & Asset Management Agent orchestrator and components."""

from __future__ import annotations

import hashlib
import io
from typing import Any
import uuid

import fitz  # PyMuPDF
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.ingestion.diagrams.diagram_vision_client import (
    BaseDiagramVisionClient,
    GeminiDiagramVisionClient,
)
from app.ingestion.diagrams.schemas import (
    CropValidationResult,
    DiagramAgentBatchSummary,
    VisionDiagramDetection,
)
from app.models.exam_data import QuestionAsset
from app.models.storage import StoredFile
from app.storage.s3 import S3StorageClient, get_s3_client

logger = get_logger(__name__)


class PageInspector:
    """Renders PDF pages or normalizes image inputs for visual diagram inspection."""

    def __init__(self, dpi: int = 200) -> None:
        self.dpi = dpi

    def render_pdf_page(self, pdf_bytes: bytes, page_number: int) -> tuple[bytes, float, float]:
        """Render 1-indexed PDF page to PNG bytes and return (png_bytes, width_pt, height_pt)."""
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        if page_number < 1 or page_number > len(doc):
            raise ValueError(f"Page {page_number} out of range (1..{len(doc)})")
        page = doc[page_number - 1]
        pix = page.get_pixmap(dpi=self.dpi)
        return pix.tobytes("png"), float(page.rect.width), float(page.rect.height)

    def normalize_image_to_png(self, image_bytes: bytes) -> tuple[bytes, int, int]:
        """Convert JPG/PNG/WebP bytes to PNG bytes and return (png_bytes, width_px, height_px)."""
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue(), img.width, img.height


class CropAndQualityValidator:
    """Crops normalized bounding boxes and validates dimensions, blank ratio, and SHA-256."""

    def __init__(
        self,
        min_width_px: int = 24,
        min_height_px: int = 24,
        max_blank_ratio: float = 0.98,
        padding_ratio: float = 0.03,
    ) -> None:
        self.min_width_px = min_width_px
        self.min_height_px = min_height_px
        self.max_blank_ratio = max_blank_ratio
        self.padding_ratio = max(0.0, float(padding_ratio))

    def crop_and_validate(
        self,
        page_png_bytes: bytes,
        normalized_bbox: list[float],
    ) -> tuple[bytes, CropValidationResult]:
        """Crop normalized [x0, y0, x1, y1] from page PNG with padding and run quality checks."""
        img = Image.open(io.BytesIO(page_png_bytes)).convert("RGB")
        w, h = img.size
        x0, y0, x1, y1 = normalized_bbox
        pad_x = self.padding_ratio * w
        pad_y = self.padding_ratio * h
        left = max(0, int(round(x0 * w - pad_x)))
        top = max(0, int(round(y0 * h - pad_y)))
        right = min(w, int(round(x1 * w + pad_x)))
        bottom = min(h, int(round(y1 * h + pad_y)))

        if right <= left or bottom <= top:
            return b"", CropValidationResult(valid=False, rejection_reason="empty_crop_box")

        cropped = img.crop((left, top, right, bottom))
        cw, ch = cropped.size
        if cw < self.min_width_px or ch < self.min_height_px:
            return b"", CropValidationResult(
                valid=False,
                width_px=cw,
                height_px=ch,
                rejection_reason=f"too_small:{cw}x{ch}",
            )

        # Estimate near-white blank ratio
        gray = cropped.convert("L")
        pixels = list(gray.getdata())
        white_count = sum(1 for p in pixels if p >= 248)
        blank_ratio = white_count / len(pixels) if pixels else 1.0
        if blank_ratio > self.max_blank_ratio:
            return b"", CropValidationResult(
                valid=False,
                width_px=cw,
                height_px=ch,
                blank_ratio=round(blank_ratio, 4),
                rejection_reason=f"blank_image:{blank_ratio:.3f}",
            )

        buf = io.BytesIO()
        cropped.save(buf, format="PNG")
        out_bytes = buf.getvalue()
        sha = hashlib.sha256(out_bytes).hexdigest()

        return out_bytes, CropValidationResult(
            valid=True,
            width_px=cw,
            height_px=ch,
            file_size_bytes=len(out_bytes),
            sha256_checksum=sha,
            blank_ratio=round(blank_ratio, 4),
        )


class AssetStorageManager:
    """Uploads validated PNG assets to private S3 and persists StoredFile + QuestionAsset."""

    def __init__(self, s3_client: S3StorageClient | None = None) -> None:
        self.s3_client = s3_client or get_s3_client()

    def persist_asset(
        self,
        db: Session,
        *,
        raw_file_id: uuid.UUID,
        primary_source_id: uuid.UUID,
        question_id: uuid.UUID,
        source_page_number: int,
        detection: VisionDiagramDetection,
        png_bytes: bytes,
        validation: CropValidationResult,
        display_order: int = 1,
    ) -> tuple[bool, uuid.UUID | None]:
        """Idempotently upload PNG to S3 and register StoredFile + QuestionAsset (needs_review).

        Returns (created_new, asset_id).
        """
        existing_sf = db.execute(
            select(StoredFile).where(
                StoredFile.sha256_checksum == validation.sha256_checksum,
                StoredFile.storage_layer == "processed",
            )
        ).scalar_one_or_none()

        if existing_sf is not None:
            existing_qa = db.execute(
                select(QuestionAsset).where(
                    QuestionAsset.question_id == question_id,
                    QuestionAsset.stored_file_id == existing_sf.file_id,
                )
            ).scalar_one_or_none()
            if existing_qa is not None:
                return False, existing_qa.asset_id

        asset_id = uuid.uuid4()
        s3_key = f"processed/assets/{raw_file_id}/{asset_id}.png"

        # Upload to private S3 and verify via head_object
        self.s3_client.client.put_object(
            Bucket=self.s3_client.bucket_name,
            Key=s3_key,
            Body=png_bytes,
            ContentType="image/png",
            Metadata={"sha256": validation.sha256_checksum},
        )
        head = self.s3_client.client.head_object(Bucket=self.s3_client.bucket_name, Key=s3_key)
        if int(head.get("ContentLength", -1)) != len(png_bytes):
            raise RuntimeError(f"S3 size mismatch after upload for {s3_key}")

        sf = existing_sf
        if sf is None:
            sf = StoredFile(
                file_id=uuid.uuid4(),
                primary_source_id=primary_source_id,
                storage_layer="processed",
                s3_bucket=self.s3_client.bucket_name,
                s3_key=s3_key,
                original_filename=f"{asset_id}.png",
                mime_type="image/png",
                file_size_bytes=validation.file_size_bytes,
                sha256_checksum=validation.sha256_checksum,
            )
            db.add(sf)
            db.flush()

        qa = QuestionAsset(
            asset_id=asset_id,
            question_id=question_id,
            stored_file_id=sf.file_id,
            role=detection.role,
            option_id=None,
            display_order=display_order,
            source_page_number=source_page_number,
            bbox={
                "x0": detection.bbox[0],
                "y0": detection.bbox[1],
                "x1": detection.bbox[2],
                "y1": detection.bbox[3],
                "dpi": 200,
                "normalized": True,
                "confidence": detection.confidence,
                "diagram_type": detection.diagram_type,
            },
            extraction_method="page_crop",
            verification_status="needs_review",
        )
        db.add(qa)
        db.commit()
        return True, asset_id


class DiagramAgentOrchestrator:
    """Coordinates PageInspector, DiagramVisionClient, CropAndQualityValidator, and AssetStorageManager."""

    def __init__(
        self,
        vision_client: BaseDiagramVisionClient | None = None,
        inspector: PageInspector | None = None,
        validator: CropAndQualityValidator | None = None,
        storage_manager: AssetStorageManager | None = None,
    ) -> None:
        self.vision_client = vision_client or GeminiDiagramVisionClient()
        self.inspector = inspector or PageInspector(dpi=200)
        self.validator = validator or CropAndQualityValidator()
        self.storage_manager = storage_manager or AssetStorageManager()

    def process_page(
        self,
        db: Session | None,
        *,
        pdf_bytes: bytes,
        raw_file_id: uuid.UUID,
        primary_source_id: uuid.UUID,
        source_page_number: int,
        questions: list[dict[str, str]],
        dry_run: bool = True,
    ) -> DiagramAgentBatchSummary:
        """Inspect one PDF page, detect diagrams, validate crops, and optionally persist."""
        summary = DiagramAgentBatchSummary(dry_run=dry_run, pages_inspected=1)
        try:
            page_png, _, _ = self.inspector.render_pdf_page(pdf_bytes, source_page_number)
            analysis = self.vision_client.analyze_page(page_png, questions, mime_type="image/png")
        except Exception as exc:
            summary.failures.append(f"page_{source_page_number}: {exc}")
            return summary

        if not analysis.has_diagram or not analysis.detections:
            return summary

        for idx, det in enumerate(analysis.detections, 1):
            if not det.has_diagram:
                continue
            summary.diagrams_detected += 1
            crop_bytes, val = self.validator.crop_and_validate(page_png, det.bbox)
            if not val.valid:
                summary.assets_rejected_quality += 1
                continue
            if dry_run or db is None:
                continue

            qid_str = det.question_id or (questions[0]["question_id"] if questions else None)
            if not qid_str:
                summary.failures.append(f"page_{source_page_number}_det_{idx}: missing_question_id")
                continue

            try:
                created, _ = self.storage_manager.persist_asset(
                    db,
                    raw_file_id=raw_file_id,
                    primary_source_id=primary_source_id,
                    question_id=uuid.UUID(qid_str),
                    source_page_number=source_page_number,
                    detection=det,
                    png_bytes=crop_bytes,
                    validation=val,
                    display_order=idx,
                )
                if created:
                    summary.assets_uploaded += 1
                    summary.db_records_created += 1
                else:
                    summary.assets_skipped_idempotent += 1
            except Exception as exc:
                db.rollback()
                summary.failures.append(f"page_{source_page_number}_det_{idx}: {exc}")

        return summary
