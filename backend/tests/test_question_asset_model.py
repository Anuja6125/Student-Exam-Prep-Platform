"""Tests for QuestionAsset ORM model, constraints, relationships, and migration 0002."""

from __future__ import annotations

from collections.abc import Generator
import importlib.util
from pathlib import Path
import uuid

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models import (
    Chapter,
    Question,
    QuestionAsset,
    QuestionOption,
    StorageSource,
    StoredFile,
    Subject,
)


def _load_migration_0002():
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0002_add_question_assets.py"
    spec = importlib.util.spec_from_file_location("m0002", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def asset_db_session() -> Generator[Session, None, None]:
    """Transactional Postgres session that runs migration 0002 upgrade and rolls back at teardown."""
    engine = get_engine()
    conn = engine.connect()
    outer_tx = conn.begin()

    # Run migration 0002 upgrade inside the outer transaction so it rolls back cleanly
    ctx = MigrationContext.configure(conn)
    with Operations.context(ctx):
        m0002 = _load_migration_0002()
        m0002.upgrade()

    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer_tx.rollback()
        conn.close()


def _seed_question_and_file(db: Session):
    subj = Subject(code=f"SUB_{uuid.uuid4().hex[:6]}", name="Physics")
    db.add(subj)
    db.flush()
    chap = Chapter(subject_id=subj.subject_id, name=f"Chap_{uuid.uuid4().hex[:6]}")
    db.add(chap)
    db.flush()

    src = StorageSource(source_name="test-src", source_type="pdf", original_filename="test.pdf")
    db.add(src)
    db.flush()

    raw_sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key=f"raw/test/{uuid.uuid4().hex}.pdf",
        storage_layer="raw",
        original_filename="test.pdf",
        sha256_checksum="a" * 64,
    )
    asset_sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key=f"processed/assets/{uuid.uuid4().hex}.png",
        storage_layer="processed",
        original_filename="diag.png",
        mime_type="image/png",
        file_extension="png",
        file_size_bytes=1024,
        sha256_checksum="b" * 64,
    )
    db.add_all([raw_sf, asset_sf])
    db.flush()

    q1 = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type="mcq_single",
        stem_markdown="Test stem 1",
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=raw_sf.file_id,
        source_page_number=1,
    )
    q2 = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type="mcq_single",
        stem_markdown="Test stem 2",
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=raw_sf.file_id,
        source_page_number=1,
    )
    db.add_all([q1, q2])
    db.flush()

    opt = QuestionOption(
        question_id=q1.question_id,
        option_label="A",
        option_text="Option A",
        is_correct=True,
        display_order=1,
    )
    db.add(opt)
    db.flush()
    return q1, q2, opt, asset_sf


def test_create_question_asset_and_multiple_relationships(asset_db_session: Session):
    """Create stem/option assets, multiple assets per question, and shared stored_file across questions."""
    db = asset_db_session
    q1, q2, opt, sf = _seed_question_and_file(db)
    bbox = {"x0": 10.0, "y0": 20.0, "x1": 200.0, "y1": 150.0, "dpi": 200}

    a1 = QuestionAsset(
        question_id=q1.question_id,
        stored_file_id=sf.file_id,
        role="stem",
        display_order=1,
        source_page_number=1,
        bbox=bbox,
        extraction_method="page_crop",
    )
    a2 = QuestionAsset(
        question_id=q1.question_id,
        stored_file_id=sf.file_id,
        role="option",
        option_id=opt.option_id,
        display_order=2,
        source_page_number=1,
        bbox=bbox,
        extraction_method="embedded_raster",
        verification_status="verified",
    )
    a3 = QuestionAsset(
        question_id=q2.question_id,
        stored_file_id=sf.file_id,
        role="stem",
        display_order=1,
        source_page_number=1,
        bbox=bbox,
        extraction_method="page_crop",
    )
    db.add_all([a1, a2, a3])
    db.flush()

    assert a1.verification_status == "needs_review"
    assert len(q1.assets) == 2
    assert len(sf.question_assets) == 3


def test_invalid_role_rejected(asset_db_session: Session):
    db = asset_db_session
    q1, _, _, sf = _seed_question_and_file(db)
    db.add(
        QuestionAsset(
            question_id=q1.question_id,
            stored_file_id=sf.file_id,
            role="invalid_role",
            source_page_number=1,
            extraction_method="page_crop",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_invalid_verification_status_rejected(asset_db_session: Session):
    db = asset_db_session
    q1, _, _, sf = _seed_question_and_file(db)
    db.add(
        QuestionAsset(
            question_id=q1.question_id,
            stored_file_id=sf.file_id,
            role="stem",
            source_page_number=1,
            extraction_method="page_crop",
            verification_status="approved",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_invalid_bbox_rejected(asset_db_session: Session):
    db = asset_db_session
    q1, _, _, sf = _seed_question_and_file(db)
    db.add(
        QuestionAsset(
            question_id=q1.question_id,
            stored_file_id=sf.file_id,
            role="stem",
            source_page_number=1,
            bbox={"x0": 200, "y0": 20, "x1": 100, "y1": 150, "dpi": 200},
            extraction_method="page_crop",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_option_asset_without_option_id_rejected(asset_db_session: Session):
    db = asset_db_session
    q1, _, _, sf = _seed_question_and_file(db)
    db.add(
        QuestionAsset(
            question_id=q1.question_id,
            stored_file_id=sf.file_id,
            role="option",
            option_id=None,
            source_page_number=1,
            extraction_method="page_crop",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_foreign_key_integrity(asset_db_session: Session):
    db = asset_db_session
    q1, _, _, _ = _seed_question_and_file(db)
    db.add(
        QuestionAsset(
            question_id=q1.question_id,
            stored_file_id=uuid.uuid4(),
            role="stem",
            source_page_number=1,
            extraction_method="page_crop",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_migration_upgrade_and_downgrade():
    """Verify migration 0002 upgrade and downgrade execute cleanly inside a rolled-back transaction."""
    engine = get_engine()
    conn = engine.connect()
    tx = conn.begin()
    try:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            m0002 = _load_migration_0002()
            m0002.upgrade()
            m0002.downgrade()
    finally:
        tx.rollback()
        conn.close()
