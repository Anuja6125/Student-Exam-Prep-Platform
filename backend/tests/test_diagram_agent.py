"""Comprehensive unit tests for Diagram Detection & Asset Management Agent."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace
import uuid

import fitz
from PIL import Image, ImageDraw
import pytest

from app.ingestion.diagrams import (
    AssetStorageManager,
    CropAndQualityValidator,
    DiagramAgentOrchestrator,
    GeminiDiagramVisionClient,
    PageInspector,
    VisionDiagramDetection,
    VisionPageAnalysis,
)


def _make_pdf_with_drawing() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(fitz.Rect(100, 100, 300, 260), color=(0, 0, 0), width=2)
    return doc.tobytes()


def _make_png_with_box(blank: bool = False) -> bytes:
    img = Image.new("RGB", (400, 400), "white")
    if not blank:
        draw = ImageDraw.Draw(img)
        draw.rectangle([50, 50, 250, 250], outline="black", width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_vision_detection_schema_rejects_invalid_bbox():
    with pytest.raises(ValueError):
        VisionDiagramDetection(bbox=[0.5, 0.2, 0.3, 0.8], confidence=0.9)
    with pytest.raises(ValueError):
        VisionDiagramDetection(bbox=[-0.1, 0.2, 0.5, 0.8], confidence=0.9)


def test_crop_and_quality_validator_detects_blank_and_valid_crops():
    validator = CropAndQualityValidator()
    blank_png = _make_png_with_box(blank=True)
    _, blank_res = validator.crop_and_validate(blank_png, [0.1, 0.1, 0.8, 0.8])
    assert blank_res.valid is False
    assert blank_res.rejection_reason.startswith("blank_image:")

    valid_png = _make_png_with_box(blank=False)
    crop_bytes, valid_res = validator.crop_and_validate(valid_png, [0.1, 0.1, 0.7, 0.7])
    assert valid_res.valid is True
    assert len(crop_bytes) > 0
    assert len(valid_res.sha256_checksum) == 64


def test_gemini_vision_client_retries_429_and_parses_json():
    calls = [0]

    class FlakyVision:
        def generate_content(self, **_kwargs):
            calls[0] += 1
            if calls[0] == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 5s.")
            payload = {
                "has_diagram": True,
                "detections": [
                    {
                        "has_diagram": True,
                        "question_id": "q-1",
                        "role": "stem",
                        "bbox": [0.1, 0.1, 0.6, 0.4],
                        "diagram_type": "circuit",
                        "confidence": 0.92,
                        "reason": "Circuit diagram",
                    }
                ],
            }
            return SimpleNamespace(text=json.dumps(payload))

    client = GeminiDiagramVisionClient(
        genai_client=SimpleNamespace(models=FlakyVision()),
        max_retries=1,
        min_request_interval_seconds=0.0,
        sleep_fn=lambda _s: None,
        clock_fn=lambda: 0.0,
    )
    res = client.analyze_page(_make_png_with_box(), [{"question_id": "q-1", "stem_markdown": "Find I"}])
    assert calls[0] == 2
    assert res.has_diagram is True
    assert res.detections[0].role == "stem"


def test_orchestrator_dry_run_and_no_diagram_false_positive():
    pdf_bytes = _make_pdf_with_drawing()

    class NoDiagramVision:
        def analyze_page(self, _img, _qs, *, mime_type="image/png"):
            return VisionPageAnalysis(has_diagram=False, detections=[])

    orch = DiagramAgentOrchestrator(vision_client=NoDiagramVision())
    summary = orch.process_page(
        None,
        pdf_bytes=pdf_bytes,
        raw_file_id=uuid.uuid4(),
        primary_source_id=uuid.uuid4(),
        source_page_number=1,
        questions=[{"question_id": str(uuid.uuid4()), "stem_markdown": "Text only"}],
        dry_run=True,
    )
    assert summary.pages_inspected == 1
    assert summary.diagrams_detected == 0
    assert summary.assets_uploaded == 0
    assert summary.failures == []


def test_asset_storage_manager_idempotency_and_needs_review():
    put_calls = []

    class FakeS3Client:
        def put_object(self, **kwargs):
            put_calls.append(kwargs["Key"])

        def head_object(self, **_kwargs):
            return {"ContentLength": 12}

    fake_s3 = SimpleNamespace(bucket_name="exam-prep-datalake-c259b675", client=FakeS3Client())
    manager = AssetStorageManager(s3_client=fake_s3)

    stored_files = []
    question_assets = []
    added = []

    class FakeResult:
        def __init__(self, val):
            self._val = val

        def scalar_one_or_none(self):
            return self._val

    class FakeDB:
        def execute(self, stmt):
            sql = str(stmt)
            if "stored_files" in sql:
                return FakeResult(stored_files[0] if stored_files else None)
            return FakeResult(question_assets[0] if question_assets else None)

        def add(self, obj):
            added.append(obj)
            if obj.__class__.__name__ == "StoredFile":
                stored_files.append(obj)
            else:
                question_assets.append(obj)

        def flush(self):
            pass

        def commit(self):
            pass

    db = FakeDB()
    det = VisionDiagramDetection(bbox=[0.1, 0.1, 0.5, 0.5], confidence=0.95, role="stem")
    from app.ingestion.diagrams.schemas import CropValidationResult

    val = CropValidationResult(valid=True, width_px=100, height_px=100, file_size_bytes=12, sha256_checksum="a" * 64)
    raw_id = uuid.uuid4()
    src_id = uuid.uuid4()
    qid = uuid.uuid4()

    created1, aid1 = manager.persist_asset(
        db,
        raw_file_id=raw_id,
        primary_source_id=src_id,
        question_id=qid,
        source_page_number=1,
        detection=det,
        png_bytes=b"123456789012",
        validation=val,
    )
    created2, aid2 = manager.persist_asset(
        db,
        raw_file_id=raw_id,
        primary_source_id=src_id,
        question_id=qid,
        source_page_number=1,
        detection=det,
        png_bytes=b"123456789012",
        validation=val,
    )

    assert created1 is True
    assert created2 is False
    assert aid1 == aid2
    assert len(put_calls) == 1
    assert len(stored_files) == 1
    assert len(question_assets) == 1
    assert question_assets[0].verification_status == "needs_review"
