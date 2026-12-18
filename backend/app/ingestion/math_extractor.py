"""Dedicated MathExtractor for equation image cropping, provenance, and optional LaTeX."""

from __future__ import annotations

import hashlib
import io
import re
import uuid

import fitz
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.schemas.document_contract import MathAssetPayload, QuestionPageSpan
from app.models.exam_data import QuestionMathAsset
from app.models.storage import StoredFile
from app.storage.s3 import S3StorageClient, get_s3_client

_MATH_SPAN_RE = re.compile(r"(=|∫|∑|√|±|≤|≥|→|∞|π|θ|α|β|γ|λ|μ|ϵ|Ω|\\frac|\\sqrt|\^|_)")


class MathExtractor:
    """Detects mathematical expressions, crops equation PNGs, and persists QuestionMathAsset."""

    def __init__(self, s3_client: S3StorageClient | None = None, dpi: int = 200) -> None:
        self.s3_client = s3_client or get_s3_client()
        self.dpi = dpi

    def extract_equations_for_spans(
        self,
        pdf_bytes: bytes,
        *,
        raw_file_id: uuid.UUID,
        source_sha256: str,
        page_spans: list[QuestionPageSpan],
    ) -> list[tuple[bytes, MathAssetPayload]]:
        """Detect math-containing spans strictly within the given QuestionPageSpan boundaries."""
        if not page_spans:
            raise ValueError("page_spans is mandatory and cannot be empty")
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        results: list[tuple[bytes, MathAssetPayload]] = []
        order = 0

        for span in page_spans:
            if span.page_number < 1 or span.page_number > len(doc):
                continue
            page = doc[span.page_number - 1]
            pw, ph = page.rect.width, page.rect.height
            sx0, sy0, sx1, sy1 = span.bbox
            span_rect = fitz.Rect(sx0 * pw, sy0 * ph, sx1 * pw, sy1 * ph)
            text_dict = page.get_text("dict")

            for block in text_dict.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    line_txt = " ".join((s.get("text") or "").strip() for s in line.get("spans", [])).strip()
                    if not line_txt or not _MATH_SPAN_RE.search(line_txt):
                        continue
                    x0, y0, x1, y1 = line["bbox"]
                    cy = (y0 + y1) / 2.0
                    if not (span_rect.y0 <= cy <= span_rect.y1 and x1 >= span_rect.x0 and x0 <= span_rect.x1):
                        continue
                    if (x1 - x0) < 8 or (y1 - y0) < 6:
                        continue
                    order += 1
                    clip = fitz.Rect(max(0.0, x0 - 4), max(0.0, y0 - 4), min(pw, x1 + 4), min(ph, y1 + 4))
                    png_bytes = page.get_pixmap(dpi=self.dpi, clip=clip).tobytes("png")
                    norm_bbox = [
                        round(max(0.0, clip.x0 / pw), 4),
                        round(max(0.0, clip.y0 / ph), 4),
                        round(min(1.0, clip.x1 / pw), 4),
                        round(min(1.0, clip.y1 / ph), 4),
                    ]
                    payload = MathAssetPayload(
                        raw_file_id=raw_file_id,
                        stored_file_id=uuid.uuid4(),
                        source_sha256=source_sha256,
                        equation_order=order,
                        source_page_number=span.page_number,
                        bbox=norm_bbox,
                        coordinate_space="normalized",
                        dpi=self.dpi,
                        latex=line_txt,
                        extraction_method="pymupdf_crop",
                        latex_verification_status="needs_review",
                        verification_status="needs_review",
                    )
                    results.append((png_bytes, payload))
        return results

    def process_question(
        self,
        db: Session | None,
        *,
        pdf_bytes: bytes,
        raw_file_id: uuid.UUID,
        primary_source_id: uuid.UUID,
        source_sha256: str,
        question_id: uuid.UUID,
        page_spans: list[QuestionPageSpan],
        dry_run: bool = True,
    ) -> list[MathAssetPayload]:
        """Extract equation PNGs within page_spans and idempotently persist StoredFile + QuestionMathAsset."""
        extracted = self.extract_equations_for_spans(
            pdf_bytes,
            raw_file_id=raw_file_id,
            source_sha256=source_sha256,
            page_spans=page_spans,
        )
        if dry_run or db is None:
            return [p for _, p in extracted]

        persisted: list[MathAssetPayload] = []
        for png_bytes, payload in extracted:
            existing = db.execute(
                select(QuestionMathAsset).where(
                    QuestionMathAsset.question_id == question_id,
                    QuestionMathAsset.equation_order == payload.equation_order,
                )
            ).scalar_one_or_none()
            if existing is not None:
                persisted.append(payload)
                continue

            math_asset_id = uuid.uuid4()
            s3_key = f"processed/math/{raw_file_id}/{math_asset_id}.png"
            sha = hashlib.sha256(png_bytes).hexdigest()

            self.s3_client.client.put_object(
                Bucket=self.s3_client.bucket_name,
                Key=s3_key,
                Body=png_bytes,
                ContentType="image/png",
                Metadata={"sha256": sha},
            )
            head = self.s3_client.client.head_object(Bucket=self.s3_client.bucket_name, Key=s3_key)
            if int(head.get("ContentLength", -1)) != len(png_bytes):
                raise RuntimeError(f"S3 size mismatch for {s3_key}")

            sf = StoredFile(
                file_id=uuid.uuid4(),
                primary_source_id=primary_source_id,
                storage_layer="processed",
                s3_bucket=self.s3_client.bucket_name,
                s3_key=s3_key,
                original_filename=f"{math_asset_id}.png",
                mime_type="image/png",
                file_size_bytes=len(png_bytes),
                sha256_checksum=sha,
            )
            db.add(sf)
            db.flush()

            qma = QuestionMathAsset(
                math_asset_id=math_asset_id,
                question_id=question_id,
                raw_file_id=raw_file_id,
                stored_file_id=sf.file_id,
                source_sha256=source_sha256,
                equation_order=payload.equation_order,
                source_page_number=page_number,
                bbox={
                    "x0": payload.bbox[0],
                    "y0": payload.bbox[1],
                    "x1": payload.bbox[2],
                    "y1": payload.bbox[3],
                    "dpi": self.dpi,
                    "coordinate_space": "normalized",
                },
                latex=payload.latex,
                extraction_method=payload.extraction_method,
                latex_verification_status="needs_review",
                verification_status="needs_review",
            )
            db.add(qma)
            db.commit()
            persisted.append(payload)
        return persisted
