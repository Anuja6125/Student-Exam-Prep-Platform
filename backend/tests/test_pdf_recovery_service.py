"""Isolated unit tests for PDFRecoveryService (no live S3 or DB mutations)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
import uuid

from botocore.exceptions import ClientError
import pytest

from app.services.pdf_recovery_service import (
    PDFRecoveryService,
    PreflightItem,
    PreflightReport,
    compute_sha256_and_size,
)


def _not_found_error() -> ClientError:
    return ClientError(
        {"Error": {"Code": "404", "Message": "Not Found"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
        "HeadObject",
    )


def test_compute_sha256_and_size(tmp_path: Path):
    pdf = tmp_path / "sample.pdf"
    content = b"%PDF-1.4\nhello world\n"
    pdf.write_bytes(content)

    sha, size = compute_sha256_and_size(pdf)
    assert size == len(content)
    assert sha == hashlib.sha256(content).hexdigest()


def test_preflight_missing_local_file(tmp_path: Path):
    db = MagicMock()
    db.execute.return_value.fetchall.return_value = [
        SimpleNamespace(
            file_id=uuid.uuid4(),
            s3_bucket="exam-prep-datalake-c259b675",
            s3_key="raw/jee/2025/missing.pdf",
            original_filename="missing.pdf",
            q_cnt=10,
        )
    ]
    svc = PDFRecoveryService(sample_data_dir=tmp_path, s3_boto_client=MagicMock())
    report = svc.run_preflight(db)
    assert report.is_valid is False
    assert report.missing_local == ["missing.pdf"]


def test_s3_upload_failure_does_not_update_db(tmp_path: Path):
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4\ncontent")
    sha, size = compute_sha256_and_size(pdf)

    s3 = MagicMock()
    s3.head_object.side_effect = _not_found_error()
    s3.put_object.side_effect = RuntimeError("S3 network error")

    db = MagicMock()
    svc = PDFRecoveryService(sample_data_dir=tmp_path, s3_boto_client=s3, max_retries=0)
    preflight = PreflightReport(
        total_db_records=1,
        matched_count=1,
        items=[
            PreflightItem(
                file_id=uuid.uuid4(),
                s3_bucket="exam-prep-datalake-c259b675",
                s3_key="raw/paper.pdf",
                original_filename="paper.pdf",
                local_path=pdf,
                file_size_bytes=size,
                sha256_checksum=sha,
                question_count=5,
            )
        ],
    )
    summary = svc.restore_pdfs(db, preflight, dry_run=False)
    assert len(summary.failed) == 1
    assert summary.db_updated == 0
    db.commit.assert_not_called()


def test_remote_size_mismatch_aborts_db_update(tmp_path: Path):
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4\ncontent")
    sha, size = compute_sha256_and_size(pdf)

    s3 = MagicMock()
    s3.head_object.side_effect = [
        _not_found_error(),
        {"ContentLength": size + 99, "Metadata": {"sha256": sha}},
    ]

    db = MagicMock()
    svc = PDFRecoveryService(sample_data_dir=tmp_path, s3_boto_client=s3)
    preflight = PreflightReport(
        total_db_records=1,
        matched_count=1,
        items=[
            PreflightItem(
                file_id=uuid.uuid4(),
                s3_bucket="exam-prep-datalake-c259b675",
                s3_key="raw/paper.pdf",
                original_filename="paper.pdf",
                local_path=pdf,
                file_size_bytes=size,
                sha256_checksum=sha,
                question_count=5,
            )
        ],
    )
    summary = svc.restore_pdfs(db, preflight, dry_run=False)
    assert len(summary.failed) == 1
    assert summary.db_updated == 0
    db.commit.assert_not_called()


def test_existing_s3_checksum_mismatch_flagged_not_overwritten(tmp_path: Path):
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4\ncontent")
    sha, size = compute_sha256_and_size(pdf)

    s3 = MagicMock()
    s3.head_object.return_value = {"ContentLength": size, "Metadata": {"sha256": "deadbeef"}}

    db = MagicMock()
    svc = PDFRecoveryService(sample_data_dir=tmp_path, s3_boto_client=s3)
    preflight = PreflightReport(
        total_db_records=1,
        matched_count=1,
        items=[
            PreflightItem(
                file_id=uuid.uuid4(),
                s3_bucket="exam-prep-datalake-c259b675",
                s3_key="raw/paper.pdf",
                original_filename="paper.pdf",
                local_path=pdf,
                file_size_bytes=size,
                sha256_checksum=sha,
                question_count=5,
            )
        ],
    )
    summary = svc.restore_pdfs(db, preflight, dry_run=False)
    assert len(summary.checksum_mismatches) == 1
    s3.put_object.assert_not_called()
    db.commit.assert_not_called()


def test_db_update_failure_recorded(tmp_path: Path):
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4\ncontent")
    sha, size = compute_sha256_and_size(pdf)

    s3 = MagicMock()
    s3.head_object.side_effect = [
        _not_found_error(),
        {"ContentLength": size, "Metadata": {"sha256": sha}},
    ]

    db = MagicMock()
    db.get.return_value = None  # Triggers RuntimeError in _update_db_record
    svc = PDFRecoveryService(sample_data_dir=tmp_path, s3_boto_client=s3)
    preflight = PreflightReport(
        total_db_records=1,
        matched_count=1,
        items=[
            PreflightItem(
                file_id=uuid.uuid4(),
                s3_bucket="exam-prep-datalake-c259b675",
                s3_key="raw/paper.pdf",
                original_filename="paper.pdf",
                local_path=pdf,
                file_size_bytes=size,
                sha256_checksum=sha,
                question_count=5,
            )
        ],
    )
    summary = svc.restore_pdfs(db, preflight, dry_run=False)
    assert summary.uploaded == 1
    assert summary.db_updated == 0
    assert len(summary.failed) == 1


def test_resume_skips_already_verified_and_completes_remaining(tmp_path: Path):
    pdf1 = tmp_path / "p1.pdf"
    pdf2 = tmp_path / "p2.pdf"
    pdf1.write_bytes(b"%PDF-1.4\none")
    pdf2.write_bytes(b"%PDF-1.4\ntwo")
    sha1, sz1 = compute_sha256_and_size(pdf1)
    sha2, sz2 = compute_sha256_and_size(pdf2)

    s3 = MagicMock()
    s3.head_object.side_effect = [
        {"ContentLength": sz1, "Metadata": {"sha256": sha1}},  # p1 already verified
        _not_found_error(),  # p2 missing -> upload
        {"ContentLength": sz2, "Metadata": {"sha256": sha2}},  # p2 post-upload check
    ]

    sf1 = SimpleNamespace(file_size_bytes=0, sha256_checksum="")
    sf2 = SimpleNamespace(file_size_bytes=0, sha256_checksum="")
    db = MagicMock()
    db.get.side_effect = [sf1, sf2]

    svc = PDFRecoveryService(sample_data_dir=tmp_path, s3_boto_client=s3)
    preflight = PreflightReport(
        total_db_records=2,
        matched_count=2,
        items=[
            PreflightItem(uuid.uuid4(), "b", "k1", "p1.pdf", pdf1, sz1, sha1, 10),
            PreflightItem(uuid.uuid4(), "b", "k2", "p2.pdf", pdf2, sz2, sha2, 10),
        ],
    )
    summary = svc.restore_pdfs(db, preflight, dry_run=False)
    assert summary.skipped_verified == 1
    assert summary.uploaded == 1
    assert summary.db_updated == 2
    assert sf1.file_size_bytes == sz1
    assert sf2.sha256_checksum == sha2
    s3.put_object.assert_called_once()


def test_preflight_fallback_directory(tmp_path: Path):
    """Preflight checks fallback_dir non-recursively when file is not in sample_data_dir."""
    sample_dir = tmp_path / "sample_data"
    sample_dir.mkdir()
    fallback_dir = tmp_path / "backend"
    fallback_dir.mkdir()

    sqp = fallback_dir / "Physics-SQP.pdf"
    sqp.write_bytes(b"%PDF-1.4\nsqp-content")
    sha, sz = compute_sha256_and_size(sqp)

    db = MagicMock()
    db.execute.return_value.fetchall.return_value = [
        SimpleNamespace(
            file_id=uuid.uuid4(),
            s3_bucket="exam-prep-datalake-c259b675",
            s3_key="raw/school-board/cbse-class-12/2024/physics/sqp/Physics-SQP.pdf",
            original_filename="Physics-SQP.pdf",
            q_cnt=1,
        )
    ]

    svc = PDFRecoveryService(
        sample_data_dir=sample_dir,
        fallback_dir=fallback_dir,
        s3_boto_client=MagicMock(),
    )
    report = svc.run_preflight(db)
    assert report.is_valid is True
    assert report.matched_count == 1
    assert report.items[0].local_path == sqp
    assert report.items[0].sha256_checksum == sha
    assert report.items[0].file_size_bytes == sz
