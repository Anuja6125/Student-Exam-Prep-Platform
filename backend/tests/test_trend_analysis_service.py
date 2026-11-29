"""Tests for the MVP Trend Analysis Engine using isolated PostgreSQL fixtures."""

from collections.abc import Generator
from decimal import Decimal
import uuid

import pytest
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models import (
    Chapter,
    Exam,
    ExamCategory,
    ExamPaper,
    ExamSession,
    MicroConcept,
    PaperQuestion,
    PaperSection,
    Question,
    QuestionMicroConcept,
    StorageSource,
    StoredFile,
    Subject,
)
from app.services.trend_analysis_service import TrendAnalysisService


@pytest.fixture()
def rollback_session() -> Generator[Session, None, None]:
    """Provide a transactional PostgreSQL session that rolls back any seeded test rows."""
    engine = get_engine()
    conn = engine.connect()
    outer_tx = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer_tx.rollback()
        conn.close()


def _create_isolated_exam(session: Session, label: str) -> Exam:
    from sqlalchemy import select

    cat = session.execute(select(ExamCategory)).scalars().first()
    if cat is None:
        cat = ExamCategory(code=f"iso-cat-{uuid.uuid4().hex[:6]}", display_name="Isolated Category")
        session.add(cat)
        session.flush()

    exam = Exam(
        category_id=cat.category_id,
        code=f"iso-{label}-{uuid.uuid4().hex[:6]}",
        name=f"Isolated {label}",
        conducting_body="College Entrance Exams",
    )
    session.add(exam)
    session.flush()
    return exam


def _seed_physics_paper(
    session: Session,
    exam: Exam,
    year: int,
    questions_spec: list[tuple[str, str, int]],
    positive_marks: Decimal = Decimal("1.00"),
) -> None:
    """Seed one Physics paper with `(chapter_name, micro_concept_name, count)` items in current tx."""
    from sqlalchemy import select

    subj = session.execute(select(Subject).where(Subject.code == "physics")).scalar_one()
    src = StorageSource(
        source_name=f"src-{uuid.uuid4().hex[:6]}",
        source_type="pdf",
        original_filename=f"phys_{year}.pdf",
    )
    session.add(src)
    session.flush()

    sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key=f"raw/test/{exam.code}/phys_{year}_{uuid.uuid4().hex[:6]}.pdf",
        storage_layer="raw",
        original_filename=f"phys_{year}.pdf",
        sha256_checksum=uuid.uuid4().hex * 2,
    )
    session.add(sf)
    session.flush()

    es = ExamSession(exam_id=exam.exam_id, exam_year=year, exam_stage="session-1")
    session.add(es)
    session.flush()

    ep = ExamPaper(
        session_id=es.session_id,
        title=f"Physics {year}",
        primary_language="en",
        raw_file_id=sf.file_id,
    )
    session.add(ep)
    session.flush()

    sec = PaperSection(
        paper_id=ep.paper_id,
        section_name="Section A",
        section_order=1,
        subject_id=subj.subject_id,
        positive_marks=positive_marks,
        negative_marks=Decimal("0.00"),
    )
    session.add(sec)
    session.flush()

    q_idx = 0
    for ch_name, mc_name, cnt in questions_spec:
        chap = session.execute(
            select(Chapter).where(Chapter.subject_id == subj.subject_id, Chapter.name == ch_name)
        ).scalar_one()
        mc = session.execute(
            select(MicroConcept).where(
                MicroConcept.chapter_id == chap.chapter_id, MicroConcept.name == mc_name
            )
        ).scalar_one()

        for _ in range(cnt):
            q_idx += 1
            q = Question(
                subject_id=subj.subject_id,
                chapter_id=chap.chapter_id,
                question_type="mcq_single",
                stem_markdown=f"Isolated {year} {ch_name} question #{q_idx}.",
                has_latex=False,
                content_hash=uuid.uuid4().hex * 2,
                raw_file_id=sf.file_id,
                validation_status="verified",
            )
            session.add(q)
            session.flush()

            session.add(
                QuestionMicroConcept(
                    question_id=q.question_id,
                    micro_concept_id=mc.micro_concept_id,
                    is_primary=True,
                )
            )
            session.add(
                PaperQuestion(
                    paper_id=ep.paper_id,
                    section_id=sec.section_id,
                    question_id=q.question_id,
                    question_number=str(q_idx),
                    display_order=q_idx,
                )
            )
    session.flush()


def test_trend_analysis_on_existing_2024_physics_data_handles_single_year_gracefully(
    rollback_session: Session,
) -> None:
    """Verify analytics on an isolated single-year 2024 Physics dataset without fabricating trends."""
    iso_exam = _create_isolated_exam(rollback_session, "single-2024")
    _seed_physics_paper(
        rollback_session,
        exam=iso_exam,
        year=2024,
        questions_spec=[
            ("Optics", "Total Internal Reflection and Critical Angle", 3),
            ("Current Electricity", "Electrical Resistance and Resistivity", 1),
            ("Atoms and Nuclei", "Bohr Model and Atomic Spectral Transitions", 1),
            ("Electromagnetic Waves", "Electromagnetic Spectrum", 1),
            (
                "Electromagnetic Induction and Alternating Currents",
                "AC Circuits, Impedance and Phasor Diagrams",
                1,
            ),
        ],
        positive_marks=Decimal("1.00"),
    )

    service = TrendAnalysisService()
    report = service.analyze(rollback_session, exam_code=iso_exam.code, subject="Physics")

    assert report.status == "partial_single_year"
    assert report.total_papers == 1
    assert report.total_questions == 7
    assert report.total_marks == 7.0

    # Rolling 5-year window dynamically anchored at 2024 -> 2020..2024
    assert report.rolling_window.window_size_years == 5
    assert report.rolling_window.start_year == 2020
    assert report.rolling_window.end_year == 2024
    assert report.rolling_window.available_years_in_window == [2024]

    # Subject distribution
    assert len(report.subject_distribution) == 1
    assert report.subject_distribution[0].subject == "Physics"
    assert report.subject_distribution[0].questions == 7
    assert report.subject_distribution[0].question_share == 1.0

    # Chapter-wise frequency (`topic_stats`)
    assert report.chapter_frequency is not None
    topics = {t["topic"]: t["questions"] for t in report.chapter_frequency["topics"]}
    assert topics["Optics"] == 3
    assert topics["Current Electricity"] == 1
    assert topics["Atoms and Nuclei"] == 1

    # Micro-concept frequency (`concept_stats`)
    assert report.micro_concept_frequency is not None
    concepts = {c["concept"] for c in report.micro_concept_frequency["concepts"]}
    assert "Electrical Resistance and Resistivity" in concepts
    assert "Bohr Model and Atomic Spectral Transitions" in concepts

    # Question-type and marks distributions
    assert report.question_type_distribution is not None
    assert report.question_type_distribution["types"][0]["type"] == "mcq"
    assert report.marks_distribution is not None
    assert report.marks_distribution["total_marks"] == 7.0

    # Single-year graceful handling: trends must NOT be fabricated
    assert report.yearly_topic_trends.available is False
    assert report.yearly_topic_trends.report is None
    assert report.yearly_topic_trends.distinct_years_found == [2024]
    assert "at least two distinct years" in (report.yearly_topic_trends.reason or "").lower()


def test_rolling_five_year_window_and_multi_year_trend_activation(
    rollback_session: Session,
) -> None:
    """When 2023 and 2024 exist, yearly_topic_trends activates; >5yr old data (2018) is excluded."""
    iso_exam = _create_isolated_exam(rollback_session, "window-5yr")
    _seed_physics_paper(
        rollback_session,
        exam=iso_exam,
        year=2018,
        questions_spec=[("Optics", "Total Internal Reflection and Critical Angle", 1)],
    )
    _seed_physics_paper(
        rollback_session,
        exam=iso_exam,
        year=2023,
        questions_spec=[("Optics", "Total Internal Reflection and Critical Angle", 1)],
    )
    _seed_physics_paper(
        rollback_session,
        exam=iso_exam,
        year=2024,
        questions_spec=[
            ("Optics", "Total Internal Reflection and Critical Angle", 3),
            ("Current Electricity", "Electrical Resistance and Resistivity", 4),
        ],
    )

    service = TrendAnalysisService(default_window_years=5)
    report = service.analyze(rollback_session, exam_code=iso_exam.code, subject="Physics")

    # 2018 is outside the rolling 5-year window [2020..2024], so only 2023 and 2024 are included
    assert report.status == "success"
    assert report.rolling_window.start_year == 2020
    assert report.rolling_window.end_year == 2024
    assert report.rolling_window.available_years_in_window == [2023, 2024]
    assert report.total_papers == 2
    assert report.total_questions == 8
    assert report.yearly_topic_trends.available is True
    assert report.yearly_topic_trends.report is not None
    assert report.yearly_topic_trends.report["years"] == [2023, 2024]


def test_empty_subject_returns_empty_report_gracefully(rollback_session: Session) -> None:
    """Subjects with no ingested questions in scope return status='empty' cleanly."""
    iso_exam = _create_isolated_exam(rollback_session, "phys-only")
    _seed_physics_paper(
        rollback_session,
        exam=iso_exam,
        year=2024,
        questions_spec=[("Optics", "Total Internal Reflection and Critical Angle", 1)],
    )

    report = TrendAnalysisService().analyze(
        rollback_session, exam_code=iso_exam.code, subject="Chemistry"
    )
    assert report.status == "empty"
    assert report.total_papers == 0
    assert report.total_questions == 0
    assert report.yearly_topic_trends.available is False

    missing_report = TrendAnalysisService().analyze(
        rollback_session, subject="NonExistentSubject"
    )
    assert missing_report.status == "empty"
    assert missing_report.total_questions == 0


def test_phase2_archetypes_and_high_yield_intelligence_in_report(
    rollback_session: Session,
) -> None:
    """Verify Phase 2 archetype clustering, recurrence, YoY changes, and high-yield intelligence."""
    iso_exam = _create_isolated_exam(rollback_session, "p2-intel")
    _seed_physics_paper(
        rollback_session,
        exam=iso_exam,
        year=2023,
        questions_spec=[
            ("Optics", "Total Internal Reflection and Critical Angle", 2),
            ("Current Electricity", "Electrical Resistance and Resistivity", 1),
        ],
    )
    _seed_physics_paper(
        rollback_session,
        exam=iso_exam,
        year=2024,
        questions_spec=[
            ("Optics", "Total Internal Reflection and Critical Angle", 4),
            ("Current Electricity", "Electrical Resistance and Resistivity", 2),
            ("Atoms and Nuclei", "Bohr Model and Atomic Spectral Transitions", 1),
        ],
    )

    service = TrendAnalysisService(default_window_years=5)
    report = service.analyze(rollback_session, exam_code=iso_exam.code, subject="Physics")

    assert report.status == "success"
    assert report.total_papers == 2
    assert report.total_questions == 10

    # 1. Archetype distribution
    assert len(report.archetype_distribution) >= 1
    conceptual = next((a for a in report.archetype_distribution if a.archetype == "conceptual"), None)
    assert conceptual is not None
    assert conceptual.total_questions == 10

    # 2. Topic recurrence intervals
    assert len(report.topic_recurrence) == 3
    optics_rec = next(r for r in report.topic_recurrence if r.topic == "Optics")
    assert optics_rec.total_questions == 6
    assert optics_rec.years_active == [2023, 2024]
    assert optics_rec.recurrence_rate == 1.0
    assert optics_rec.current_streak_years == 2

    # 3. YoY changes
    assert len(report.yoy_topic_changes) >= 2
    optics_yoy = next(y for y in report.yoy_topic_changes if y.topic == "Optics")
    assert optics_yoy.from_year == 2023
    assert optics_yoy.to_year == 2024
    assert optics_yoy.delta == 2
    assert optics_yoy.trajectory == "rising"

    atoms_yoy = next(y for y in report.yoy_topic_changes if y.topic == "Atoms and Nuclei")
    assert atoms_yoy.trajectory == "new_entry"

    # 4. High-yield topic intelligence
    hy = report.high_yield_intelligence
    assert hy is not None
    assert hy.is_prediction is False
    assert "Historical pattern" in hy.disclaimer
    assert len(hy.ranked_topics) == 3
    assert hy.ranked_topics[0].topic == "Optics"
    assert "Tier 1" in hy.ranked_topics[0].yield_tier

    # 5. Data quality safeguards
    safeguards = report.data_quality_safeguards
    assert safeguards is not None
    assert safeguards.is_critic_verified_only is True
    assert safeguards.available_years_found == [2023, 2024]


def test_verified_only_safeguard_excludes_unverified_questions(
    rollback_session: Session,
) -> None:
    """Questions not marked 'verified' must be held out under only_verified=True."""
    from sqlalchemy import select

    iso_exam = _create_isolated_exam(rollback_session, "verify-gate")
    subj = rollback_session.execute(select(Subject).where(Subject.code == "physics")).scalar_one()

    # Seed one verified paper with 2 questions
    _seed_physics_paper(
        rollback_session,
        exam=iso_exam,
        year=2024,
        questions_spec=[("Optics", "Total Internal Reflection and Critical Angle", 2)],
    )

    # Update one of iso_exam's questions to 'auto_validated'
    q_to_modify = rollback_session.execute(
        select(Question)
        .join(PaperQuestion, PaperQuestion.question_id == Question.question_id)
        .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
        .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
        .where(ExamSession.exam_id == iso_exam.exam_id)
    ).scalars().first()
    assert q_to_modify is not None
    q_to_modify.validation_status = "auto_validated"
    rollback_session.flush()

    service = TrendAnalysisService()

    # With only_verified=True (default)
    report_verified = service.analyze(
        rollback_session, exam_code=iso_exam.code, only_verified=True
    )
    # The auto_validated question should be held out
    assert report_verified.data_quality_safeguards is not None
    assert report_verified.data_quality_safeguards.is_critic_verified_only is True
    assert report_verified.data_quality_safeguards.total_unverified_questions_held_out == 1
    assert report_verified.total_questions == 1

    # With only_verified=False (exploratory)
    report_all = service.analyze(
        rollback_session, exam_code=iso_exam.code, only_verified=False
    )
    assert report_all.data_quality_safeguards is not None
    assert report_all.data_quality_safeguards.is_critic_verified_only is False
    assert report_all.total_questions == 2
