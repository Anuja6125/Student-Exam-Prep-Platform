"""Unit tests for Stage 2 DiagramExtractionService (PyMuPDF + mocked S3/DB)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
import uuid

from botocore.exceptions import ClientError
import fitz
import pytest

from app.services.diagram_extraction_service import (
    DetectedVisualRegion,
    DiagramExtractionService,
)


def _not_found_error() -> ClientError:
    return ClientError(
        {"Error": {"Code": "404", "Message": "Not Found"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
        "HeadObject",
    )


def _make_sample_pdf(path: Path, *, with_vector: bool = True, with_raster: bool = False) -> Path:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), "Q1. Find the equivalent resistance in the circuit below.")
    if with_vector:
        page.draw_rect(fitz.Rect(60, 90, 220, 190), color=(0, 0, 0), width=1.5)
    if with_raster:
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), 0)
        pix.set_rect(pix.irect, (255, 0, 0))
        page.insert_image(fitz.Rect(250, 90, 310, 150), pixmap=pix)
    page.insert_text((50, 260), "Q2. Next question on the same page.")
    doc.save(str(path))
    doc.close()
    return path


def test_pdf_page_loading_and_missing_page(tmp_path: Path):
    pdf = _make_sample_pdf(tmp_path / "test.pdf")
    svc = DiagramExtractionService(s3_boto_client=MagicMock())
    doc = svc.open_pdf(pdf)
    try:
        p1 = svc.get_page(doc, 1)
        assert p1.number == 0
        with pytest.raises(IndexError):
            svc.get_page(doc, 2)
    finally:
        doc.close()


def test_vector_and_raster_detection_and_multi_question_band(tmp_path: Path):
    pdf = _make_sample_pdf(tmp_path / "multi.pdf", with_vector=True, with_raster=True)
    svc = DiagramExtractionService(s3_boto_client=MagicMock())
    doc = svc.open_pdf(pdf)
    try:
        page = svc.get_page(doc, 1)
        y0, y1, amb = svc.locate_question_vertical_band(
            page,
            "Q1. Find the equivalent resistance",
            "Q2. Next question",
        )
        assert amb is False
        assert y0 < 70 and y1 < 270
        regions = svc.detect_visual_regions(page, y_min=y0, y_max=y1, ambiguous=amb)
        methods = {r.extraction_method for r in regions}
        assert "page_crop" in methods
        assert "embedded_raster" in methods
    finally:
        doc.close()


def test_valid_crop_rendering_sha256_and_dimensions(tmp_path: Path):
    pdf = _make_sample_pdf(tmp_path / "crop.pdf")
    svc = DiagramExtractionService(s3_boto_client=MagicMock(), dpi=200)
    doc = svc.open_pdf(pdf)
    try:
        page = svc.get_page(doc, 1)
        reg = DetectedVisualRegion(x0=60, y0=90, x1=220, y1=190, extraction_method="page_crop")
        asset = svc.render_region_to_png(
            page,
            reg,
            question_id=uuid.uuid4(),
            raw_file_id=uuid.uuid4(),
            source_page_number=1,
        )
        assert asset.width_px > 0 and asset.height_px > 0
        assert asset.file_size_bytes == len(asset.png_bytes)
        assert asset.sha256_checksum == hashlib.sha256(asset.png_bytes).hexdigest()
        assert asset.s3_key.startswith("processed/assets/")
    finally:
        doc.close()


def test_invalid_bbox_and_empty_crop_rejected(tmp_path: Path):
    pdf = _make_sample_pdf(tmp_path / "inv.pdf")
    svc = DiagramExtractionService(s3_boto_client=MagicMock())
    doc = svc.open_pdf(pdf)
    try:
        page = svc.get_page(doc, 1)
        with pytest.raises(ValueError):
            svc.render_region_to_png(
                page,
                DetectedVisualRegion(x0=200, y0=90, x1=100, y1=190, extraction_method="page_crop"),
                question_id=uuid.uuid4(),
                raw_file_id=uuid.uuid4(),
                source_page_number=1,
            )
    finally:
        doc.close()


def test_s3_upload_failure_checksum_mismatch_db_failure_and_idempotency(tmp_path: Path):
    pdf = _make_sample_pdf(tmp_path / "persist.pdf")
    svc_render = DiagramExtractionService(s3_boto_client=MagicMock())
    doc = svc_render.open_pdf(pdf)
    try:
        page = svc_render.get_page(doc, 1)
        reg = DetectedVisualRegion(x0=60, y0=90, x1=220, y1=190, extraction_method="page_crop")
        asset = svc_render.render_region_to_png(
            page, reg, question_id=uuid.uuid4(), raw_file_id=uuid.uuid4(), source_page_number=1
        )
    finally:
        doc.close()

    src_id = uuid.uuid4()

    # 1. S3 upload failure -> DB not committed
    s3_fail = MagicMock()
    s3_fail.head_object.side_effect = _not_found_error()
    s3_fail.put_object.side_effect = RuntimeError("S3 down")
    db1 = MagicMock()
    res1 = DiagramExtractionService(s3_boto_client=s3_fail, max_retries=0).persist_assets(
        db1, [asset], primary_source_id=src_id, dry_run=False
    )
    assert len(res1.failed) == 1
    assert res1.db_created == 0

    # 2. Checksum mismatch -> skipped, not overwritten
    s3_mis = MagicMock()
    s3_mis.head_object.return_value = {"ContentLength": asset.file_size_bytes, "Metadata": {"sha256": "bad"}}
    db2 = MagicMock()
    res2 = DiagramExtractionService(s3_boto_client=s3_mis).persist_assets(
        db2, [asset], primary_source_id=src_id, dry_run=False
    )
    assert len(res2.checksum_mismatches) == 1
    s3_mis.put_object.assert_not_called()

    # 3. DB transaction failure -> rollback called
    s3_ok = MagicMock()
    s3_ok.head_object.side_effect = [
        _not_found_error(),
        {"ContentLength": asset.file_size_bytes, "Metadata": {"sha256": asset.sha256_checksum}},
    ]
    db3 = MagicMock()
    db3.execute.return_value.scalars.return_value.first.return_value = None
    db3.commit.side_effect = RuntimeError("DB constraint error")
    res3 = DiagramExtractionService(s3_boto_client=s3_ok).persist_assets(
        db3, [asset], primary_source_id=src_id, dry_run=False
    )
    assert len(res3.failed) == 1
    db3.rollback.assert_called_once()

    # 4. Idempotent rerun -> skips S3 upload and skips duplicate QuestionAsset
    s3_idemp = MagicMock()
    s3_idemp.head_object.return_value = {
        "ContentLength": asset.file_size_bytes,
        "Metadata": {"sha256": asset.sha256_checksum},
    }
    db4 = MagicMock()
    db4.execute.return_value.scalars.return_value.first.side_effect = [
        SimpleNamespace(file_id=uuid.uuid4()),
        SimpleNamespace(asset_id=uuid.uuid4()),
    ]
    res4 = DiagramExtractionService(s3_boto_client=s3_idemp).persist_assets(
        db4, [asset], primary_source_id=src_id, dry_run=False
    )
    assert res4.skipped_idempotent == 1
    assert res4.db_created == 0
    s3_idemp.put_object.assert_not_called()


def test_filters_full_page_scans_and_borders_while_preserving_valid_graphs(tmp_path: Path):
    """Task 3D: Exclude full-page raster scans and page-border vectors while preserving small/medium graphs."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    # 1. Full-page raster scan (reproduces Assets #1-#4) -> should be filtered out
    scan_pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 100), 0)
    scan_pix.set_rect(scan_pix.irect, (240, 240, 240))
    page.insert_image(fitz.Rect(30, 40, 560, 760), pixmap=scan_pix)

    # 2. Page-sized border vector rect (reproduces Assets #9-#12) -> should be filtered out
    page.draw_rect(fitz.Rect(29, 29, 567, 811), color=(0, 0, 0), width=1.0)

    # 3. Valid small embedded-raster graph (reproduces Assets #5-#8) -> must be preserved
    g_pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), 0)
    g_pix.set_rect(g_pix.irect, (0, 0, 0))
    page.insert_image(fitz.Rect(302, 350, 358, 402), pixmap=g_pix)

    # 4. Valid localized vector diagram -> must be preserved
    page.draw_rect(fitz.Rect(80, 120, 240, 220), color=(0, 0, 0), width=1.5)

    pdf_path = tmp_path / "mixed_3d.pdf"
    doc.save(str(pdf_path))
    doc.close()

    svc = DiagramExtractionService(s3_boto_client=MagicMock())
    d = svc.open_pdf(pdf_path)
    try:
        regions = svc.detect_visual_regions(svc.get_page(d, 1))
        assert len(regions) == 2
        methods = {r.extraction_method for r in regions}
        assert methods == {"embedded_raster", "page_crop"}
        # Ensure full-page scan & border were excluded
        for r in regions:
            assert (r.x1 - r.x0) < 400
            assert (r.y1 - r.y0) < 400
    finally:
        d.close()
