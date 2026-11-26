"""Verification tests for the verified JEE Main demonstration dataset (rolled back; zero DB writes)."""

from __future__ import annotations

from collections.abc import Generator
import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.db.session import get_engine
from scripts.import_demo_dataset import (
    BUNDLES_DIR,
    CATALOG_PATH,
    validate_and_dry_run_demo_dataset,
)


@pytest.fixture()
def rollback_session() -> Generator[Session, None, None]:
    engine = get_engine()
    conn = engine.connect()
    tx = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        tx.rollback()
        conn.close()


def test_demo_dataset_bundles_schema_eligibility_and_grading(rollback_session: Session) -> None:
    """Confirm >=10 real verified questions pass schema, loader, and MockTestService checks cleanly."""
    assert CATALOG_PATH.exists()
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    assert catalog["total_questions"] >= 10
    assert len(list(BUNDLES_DIR.glob("*_demo_bundle.json"))) == catalog["total_papers"]

    report = validate_and_dry_run_demo_dataset(rollback_session)
    assert report["database_committed"] is False
    assert report["total_demo_questions"] == 12
    assert report["all_schema_valid"] is True
    assert report["all_mock_test_eligible"] is True
    assert report["subject_counts"] == {"Chemistry": 5, "Mathematics": 3, "Physics": 4}
    assert report["question_type_counts"]["mcq_single"] == 9
    assert report["question_type_counts"]["numerical"] == 3
    for subj_stats in report["mock_test_flow_checks"].values():
        assert subj_stats["submitted_correct"] == subj_stats["eligible_demo_questions"]
