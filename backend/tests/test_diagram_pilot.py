"""Unit tests for Task 3A 5-page Diagram Extraction Pilot Runner."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
import uuid

from botocore.exceptions import ClientError
import fitz

from scripts.run_diagram_pilot import run_pilot, select_pilot_pages


def _not_found_error() -> ClientError:
    return ClientError(
        {"Error": {"Code": "404", "Message": "Not Found"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
        "HeadObject",
    )


def _sample_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), "Q1. Find the equivalent resistance in the circuit below.")
    page.draw_rect(fitz.Rect(60, 90, 220, 190), color=(0, 0, 0), width=1.5)
    page.insert_text((50, 260), "Q2. Calculate current in the diagram below.")
    page.draw_rect(fitz.Rect(60, 290, 220, 390), color=(0, 0, 0), width=1.5)
    data = doc.tobytes()
    doc.close()
    return data


def test_select_pilot_pages_includes_shared_page():
    f1, f2, f3, f4, f5 = [uuid.uuid4() for _ in range(5)]
    src = uuid.uuid4()
    rows = [
        SimpleNamespace(question_id=uuid.uuid4(), raw_file_id=f1, source_page_number=1, stem_markdown="See diagram below", primary_source_id=src, s3_bucket="b", s3_key="k1"),
        SimpleNamespace(question_id=uuid.uuid4(), raw_file_id=f1, source_page_number=1, stem_markdown="See figure below", primary_source_id=src, s3_bucket="b", s3_key="k1"),
        SimpleNamespace(question_id=uuid.uuid4(), raw_file_id=f2, source_page_number=2, stem_markdown="See graph below", primary_source_id=src, s3_bucket="b", s3_key="k2"),
        SimpleNamespace(question_id=uuid.uuid4(), raw_file_id=f3, source_page_number=3, stem_markdown="See circuit below", primary_source_id=src, s3_bucket="b", s3_key="k3"),
        SimpleNamespace(question_id=uuid.uuid4(), raw_file_id=f4, source_page_number=4, stem_markdown="See plot below", primary_source_id=src, s3_bucket="b", s3_key="k4"),
        SimpleNamespace(question_id=uuid.uuid4(), raw_file_id=f5, source_page_number=5, stem_markdown="See chart below", primary_source_id=src, s3_bucket="b", s3_key="k5"),
    ]
    db = MagicMock()
    db.execute.return_value.fetchall.return_value = rows

    selected = select_pilot_pages(db, limit=5)
    assert len(selected) == 5
    assert any(len(t.questions) > 1 for t in selected)


def test_run_pilot_dry_run_and_execute():
    f1 = uuid.uuid4()
    src = uuid.uuid4()
    rows = [
        SimpleNamespace(
            question_id=uuid.uuid4(),
            raw_file_id=f1,
            source_page_number=1,
            stem_markdown="Q1. Find the equivalent resistance in the circuit below.",
            primary_source_id=src,
            s3_bucket="exam-prep-datalake-c259b675",
            s3_key="raw/k1.pdf",
        ),
        SimpleNamespace(
            question_id=uuid.uuid4(),
            raw_file_id=f1,
            source_page_number=1,
            stem_markdown="Q2. Calculate current in the diagram below.",
            primary_source_id=src,
            s3_bucket="exam-prep-datalake-c259b675",
            s3_key="raw/k1.pdf",
        ),
    ]
    pdf_bytes = _sample_pdf_bytes()

    s3 = MagicMock()
    s3.get_object.side_effect = lambda **kw: {"Body": BytesIO(pdf_bytes)}
    s3.head_object.side_effect = _not_found_error()

    db = MagicMock()
    db.execute.return_value.fetchall.return_value = rows

    # Dry-run: 0 uploads, 0 DB writes
    res_dry = run_pilot(db, dry_run=True, limit=5, s3_client=s3)
    assert res_dry["dry_run"] is True
    assert res_dry["pages_selected"] == 1
    assert res_dry["regions_detected"] >= 2
    assert res_dry["uploaded"] == 0
    s3.put_object.assert_not_called()
