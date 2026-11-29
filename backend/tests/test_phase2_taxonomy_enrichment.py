"""Phase 2 tests for TaxonomyEnrichmentService (multi-signal rules, Gemini validation, dry-run, idempotency)."""

from collections.abc import Generator
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.session import get_engine
from app.models import (
    EXAM_DATA_SCHEMA,
    STORAGE_SCHEMA,
    Chapter,
    MicroConcept,
    Question,
    QuestionMicroConcept,
    QuestionOption,
    StorageSource,
    StoredFile,
    Subject,
)
from app.services.taxonomy_enrichment_service import (
    GeminiTaxonomyOutput,
    TaxonomyEnrichmentService,
)


@pytest.fixture()
def pg_taxonomy_session() -> Generator[Session, None, None]:
    """Isolated PostgreSQL transaction that rolls back all seeded test fixtures on teardown."""
    engine = get_engine()
    conn = engine.connect()
    outer_tx = conn.begin()
    try:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {STORAGE_SCHEMA}"))
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {EXAM_DATA_SCHEMA}"))
        Base.metadata.create_all(bind=conn)
        session = Session(bind=conn, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
    finally:
        outer_tx.rollback()
        conn.close()


def _create_base_fixtures(session: Session) -> tuple[Subject, StoredFile]:
    subj = session.execute(select(Subject).where(Subject.code == "physics")).scalar_one_or_none()
    if subj is None:
        subj = Subject(code="physics", name="Physics")
        session.add(subj)
        session.flush()

    src = StorageSource(source_name="Tax Test", source_type="pdf", original_filename="tax.pdf")
    session.add(src)
    session.flush()
    sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key="raw/test/tax_test.pdf",
        storage_layer="raw",
        original_filename="tax_test.pdf",
        sha256_checksum="9" * 64,
    )
    session.add(sf)
    session.flush()
    return subj, sf


def test_deterministic_multi_signal_classification_and_dry_run_makes_no_writes(
    pg_taxonomy_session: Session,
) -> None:
    subj, sf = _create_base_fixtures(pg_taxonomy_session)
    q = Question(
        subject_id=subj.subject_id,
        chapter_id=None,
        question_type="mcq_single",
        stem_markdown="A coil of insulated copper wire has resistivity \\rho. What is the total resistance?",
        has_latex=True,
        content_hash="1" * 64,
        raw_file_id=sf.file_id,
        validation_status="unverified",
    )
    pg_taxonomy_session.add(q)
    pg_taxonomy_session.flush()
    pg_taxonomy_session.add(
        QuestionOption(
            question_id=q.question_id,
            option_label="A",
            option_text="$\\frac{4\\rho ND}{d^2}$",
            is_correct=True,
            display_order=1,
        )
    )
    pg_taxonomy_session.flush()

    svc = TaxonomyEnrichmentService(enable_gemini_fallback=False)
    report = svc.enrich_questions(pg_taxonomy_session, dry_run=True, question_ids=[q.question_id])

    assert report.dry_run is True
    assert report.classified_count == 1
    prop = report.proposals[0]
    assert prop.proposed_chapter == "Current Electricity"
    assert prop.proposed_micro_concepts == ["Electrical Resistance and Resistivity"]
    assert prop.classification_method == "deterministic"
    assert len(prop.matched_signals) >= 2
    assert prop.confidence >= 0.75

    # Verify dry-run performed zero database writes to question.chapter_id
    pg_taxonomy_session.refresh(q)
    assert q.chapter_id is None


def test_single_keyword_below_threshold_remains_unclassified(
    pg_taxonomy_session: Session,
) -> None:
    subj, sf = _create_base_fixtures(pg_taxonomy_session)
    # Only mentions "resistivity" once with no second signal, formula, or option evidence
    q = Question(
        subject_id=subj.subject_id,
        chapter_id=None,
        question_type="mcq_single",
        stem_markdown="Define resistivity briefly.",
        has_latex=False,
        content_hash="2" * 64,
        raw_file_id=sf.file_id,
        validation_status="unverified",
    )
    pg_taxonomy_session.add(q)
    pg_taxonomy_session.flush()

    svc = TaxonomyEnrichmentService(enable_gemini_fallback=False)
    report = svc.enrich_questions(pg_taxonomy_session, dry_run=False, question_ids=[q.question_id])

    assert report.classified_count == 0
    assert report.requires_review_count == 1
    prop = report.proposals[0]
    assert prop.proposed_chapter is None
    assert prop.requires_human_review is True
    assert prop.status == "requires_human_review"
    pg_taxonomy_session.refresh(q)
    assert q.chapter_id is None


def test_invalid_non_canonical_gemini_output_is_rejected(
    pg_taxonomy_session: Session,
) -> None:
    subj, sf = _create_base_fixtures(pg_taxonomy_session)
    q = Question(
        subject_id=subj.subject_id,
        chapter_id=None,
        question_type="mcq_single",
        stem_markdown="Ambiguous question requiring Gemini fallback.",
        has_latex=False,
        content_hash="3" * 64,
        raw_file_id=sf.file_id,
        validation_status="unverified",
    )
    pg_taxonomy_session.add(q)
    pg_taxonomy_session.flush()

    # Fake Gemini returning an invented non-canonical chapter name
    fake_gemini = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **kw: SimpleNamespace(
                parsed=GeminiTaxonomyOutput(
                    chapter_name="Invented Quantum Warp Chapter",
                    micro_concepts=["Invented Concept"],
                    supporting_signals=["sig1", "sig2"],
                    reasoning="Hallucinated chapter.",
                )
            )
        )
    )
    svc = TaxonomyEnrichmentService(
        api_key="test", genai_client=fake_gemini, enable_gemini_fallback=True
    )
    report = svc.enrich_questions(pg_taxonomy_session, dry_run=False, question_ids=[q.question_id])

    assert report.classified_count == 0
    assert report.requires_review_count == 1
    assert report.proposals[0].proposed_chapter is None
    assert "non_canonical_chapter_rejected" in report.proposals[0].matched_signals
    pg_taxonomy_session.refresh(q)
    assert q.chapter_id is None


def test_idempotency_and_duplicate_prevention(pg_taxonomy_session: Session) -> None:
    subj, sf = _create_base_fixtures(pg_taxonomy_session)
    q = Question(
        subject_id=subj.subject_id,
        chapter_id=None,
        question_type="mcq_single",
        stem_markdown="Which statement is true for radio waves and gamma rays?",
        has_latex=False,
        content_hash="4" * 64,
        raw_file_id=sf.file_id,
        validation_status="unverified",
    )
    pg_taxonomy_session.add(q)
    pg_taxonomy_session.flush()
    pg_taxonomy_session.add(
        QuestionOption(
            question_id=q.question_id,
            option_label="D",
            option_text="The energy of radio waves is lesser than that of gamma rays.",
            is_correct=True,
            display_order=1,
        )
    )
    pg_taxonomy_session.flush()

    svc = TaxonomyEnrichmentService(enable_gemini_fallback=False)

    # First live run applies the classification
    run1 = svc.enrich_questions(pg_taxonomy_session, dry_run=False, question_ids=[q.question_id])
    assert run1.classified_count == 1
    assert run1.proposals[0].status == "applied"
    pg_taxonomy_session.refresh(q)
    assert q.chapter_id is not None

    ch_count_1 = pg_taxonomy_session.execute(select(func.count()).select_from(Chapter)).scalar_one()
    mc_count_1 = pg_taxonomy_session.execute(select(func.count()).select_from(MicroConcept)).scalar_one()

    # Second live run skips already-classified question and creates zero duplicate taxonomy rows
    run2 = svc.enrich_questions(pg_taxonomy_session, dry_run=False, question_ids=[q.question_id])
    assert run2.classified_count == 0
    assert run2.skipped_already_classified_count == 1
    assert run2.proposals[0].status == "skipped_already_classified"

    ch_count_2 = pg_taxonomy_session.execute(select(func.count()).select_from(Chapter)).scalar_one()
    mc_count_2 = pg_taxonomy_session.execute(select(func.count()).select_from(MicroConcept)).scalar_one()
    assert ch_count_1 == ch_count_2
    assert mc_count_1 == mc_count_2


def test_verified_records_are_never_overwritten(pg_taxonomy_session: Session) -> None:
    subj, sf = _create_base_fixtures(pg_taxonomy_session)
    custom_ch = pg_taxonomy_session.execute(
        select(Chapter).where(
            Chapter.subject_id == subj.subject_id,
            func.lower(func.trim(Chapter.name)) == "thermodynamics",
        )
    ).scalars().first()
    if custom_ch is None:
        custom_ch = Chapter(subject_id=subj.subject_id, name="Thermodynamics")
        pg_taxonomy_session.add(custom_ch)
        pg_taxonomy_session.flush()

    # Even though text mentions radio waves, this question is already human-verified under Thermodynamics
    q = Question(
        subject_id=subj.subject_id,
        chapter_id=custom_ch.chapter_id,
        question_type="mcq_single",
        stem_markdown="Which statement is true for radio waves and gamma rays?",
        has_latex=False,
        content_hash="5" * 64,
        raw_file_id=sf.file_id,
        validation_status="verified",
    )
    pg_taxonomy_session.add(q)
    pg_taxonomy_session.flush()

    svc = TaxonomyEnrichmentService(enable_gemini_fallback=False)
    report = svc.enrich_questions(pg_taxonomy_session, dry_run=False, question_ids=[q.question_id])

    assert report.skipped_verified_count == 1
    assert report.proposals[0].status == "skipped_verified"
    assert report.proposals[0].proposed_chapter == "Thermodynamics"
    pg_taxonomy_session.refresh(q)
    assert q.chapter_id == custom_ch.chapter_id
