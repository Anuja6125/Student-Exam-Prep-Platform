"""Unit tests for MathExtractor boundary-scoped equation cropping and multi-page support."""

from __future__ import annotations

from types import SimpleNamespace
import uuid

import fitz

from app.ingestion.math_extractor import MathExtractor
from app.ingestion.schemas.document_contract import QuestionPageSpan


def _make_multipage_pdf() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 100), "Q1: Find E = mc^2", fontsize=12)
    p1.insert_text((72, 500), "Q2: Adjacent equation F = ma", fontsize=12)
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 100), "Q1 cont: v = u + at", fontsize=12)
    return doc.tobytes()


def test_math_extractor_respects_question_page_span_and_multipage():
    pdf_bytes = _make_multipage_pdf()
    extractor = MathExtractor(s3_client=SimpleNamespace(bucket_name="b", client=None))

    assets = extractor.process_question(
        None,
        pdf_bytes=pdf_bytes,
        raw_file_id=uuid.uuid4(),
        primary_source_id=uuid.uuid4(),
        source_sha256="a" * 64,
        question_id=uuid.uuid4(),
        page_spans=[
            QuestionPageSpan(page_number=1, bbox=[0.05, 0.05, 0.95, 0.30]),
            QuestionPageSpan(page_number=2, bbox=[0.05, 0.05, 0.95, 0.30]),
        ],
        dry_run=True,
    )
    assert len(assets) == 2
    assert assets[0].equation_order == 1
    assert assets[0].source_page_number == 1
    assert "E = mc^2" in (assets[0].latex or "")
    assert assets[1].equation_order == 2
    assert assets[1].source_page_number == 2
    assert "v = u + at" in (assets[1].latex or "")
