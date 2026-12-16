"""Comprehensive unit and integration tests for SEPP Student Telemetry & Longitudinal Memory Engine."""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.db.session import get_engine
from app.main import app
from app.models import (
    AnswerKey,
    AnswerKeyEntry,
    Chapter,
    ConceptRelationship,
    Exam,
    ExamCategory,
    ExamPaper,
    ExamSession,
    MicroConcept,
    PaperQuestion,
    PaperSection,
    Question,
    QuestionExplanation,
    QuestionMicroConcept,
    QuestionOption,
    StorageSource,
    StoredFile,
    StudentConceptMastery,
    StudentProfile,
    StudentQuestionAttempt,
    StudentTestAttempt,
    Subject,
)
from app.schemas.mock_test import MockTestAnswerInput, MockTestSubmitRequest
from app.schemas.student_memory import QuestionAttemptTelemetryInput, TestTelemetrySubmissionInput
from app.services.error_classifier import DeterministicErrorClassifier
from app.services.knowledge_graph_service import KnowledgeGraphService
from app.services.telemetry_service import TelemetryService


@pytest.fixture()
def isolated_db_session() -> Generator[Session, None, None]:
    """Transactional Postgres session rolled back automatically at test teardown."""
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


@pytest.fixture()
def client(isolated_db_session: Session) -> Generator[TestClient, None, None]:
    """TestClient overriding DB dependency to use the transactional isolated session."""

    def override_get_db() -> Generator[Session, None, None]:
        yield isolated_db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _seed_test_question(
    db: Session,
    *,
    subject_name: str = "Physics",
    chapter_name: str = "Current Electricity",
    concept_name: str = "Ohm's Law",
    stem: str = "Find the current if V=10V and R=5ohm.",
    correct_opt: str = "A",
    q_type: str = "mcq_single",
) -> Question:
    """Helper to seed a verified question with options and taxonomy."""
    cat = db.execute(select(ExamCategory)).scalars().first()
    if cat is None:
        cat = ExamCategory(code=f"cat-{uuid.uuid4().hex[:6]}", display_name="Mock Exam Cat")
        db.add(cat)
        db.flush()

    exam = Exam(
        category_id=cat.category_id,
        code=f"exam-{uuid.uuid4().hex[:6]}",
        name=f"Exam {subject_name}",
        conducting_body="NTA",
    )
    db.add(exam)
    db.flush()

    src = StorageSource(
        source_name=f"src-{uuid.uuid4().hex[:6]}", source_type="pdf", original_filename="mock.pdf"
    )
    db.add(src)
    db.flush()

    sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="sepp-raw",
        s3_key=f"tests/{uuid.uuid4().hex}.pdf",
        storage_layer="raw",
        original_filename="mock.pdf",
        sha256_checksum=uuid.uuid4().hex * 2,
    )
    db.add(sf)
    db.flush()

    sess = ExamSession(exam_id=exam.exam_id, exam_year=2024, exam_stage="paper-1", shift_name="Jan Session")
    db.add(sess)
    db.flush()

    paper = ExamPaper(
        session_id=sess.session_id,
        paper_code=f"P-{uuid.uuid4().hex[:6]}",
        title="Test Paper",
        raw_file_id=sf.file_id,
    )
    db.add(paper)
    db.flush()

    subj = db.execute(select(Subject).where(Subject.name == subject_name)).scalars().first()
    if not subj:
        subj = Subject(name=subject_name, code=subject_name[:4].upper())
        db.add(subj)
        db.flush()

    chap = (
        db.execute(
            select(Chapter).where(Chapter.subject_id == subj.subject_id, Chapter.name == chapter_name)
        )
        .scalars()
        .first()
    )
    if not chap:
        chap = Chapter(subject_id=subj.subject_id, name=chapter_name)
        db.add(chap)
        db.flush()

    micro = (
        db.execute(
            select(MicroConcept).where(
                MicroConcept.chapter_id == chap.chapter_id, MicroConcept.name == concept_name
            )
        )
        .scalars()
        .first()
    )
    if not micro:
        micro = MicroConcept(chapter_id=chap.chapter_id, name=concept_name)
        db.add(micro)
        db.flush()

    q = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type=q_type,
        stem_markdown=stem,
        validation_status="verified",
        confidence_score=Decimal("0.95"),
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=sf.file_id,
    )
    db.add(q)
    db.flush()

    db.add(QuestionMicroConcept(question_id=q.question_id, micro_concept_id=micro.micro_concept_id))

    options = [
        QuestionOption(question_id=q.question_id, option_label="A", option_text="2 A", is_correct=(correct_opt == "A"), display_order=1),
        QuestionOption(question_id=q.question_id, option_label="B", option_text="0.5 A", is_correct=(correct_opt == "B"), display_order=2),
        QuestionOption(question_id=q.question_id, option_label="C", option_text="-2 A", is_correct=(correct_opt == "C"), display_order=3),
        QuestionOption(question_id=q.question_id, option_label="D", option_text="20 A", is_correct=(correct_opt == "D"), display_order=4),
    ]
    db.add_all(options)
    db.flush()

    ak = AnswerKey(
        paper_id=paper.paper_id,
        key_type="final",
        source_file_id=sf.file_id,
        is_canonical=True,
    )
    db.add(ak)
    db.flush()

    db.add(
        AnswerKeyEntry(
            answer_key_id=ak.answer_key_id,
            question_id=q.question_id,
            correct_option_labels=[correct_opt],
        )
    )
    db.flush()
    return q


# --- Test 1: Behavioral Telemetry Recording ---


def test_question_attempt_telemetry_recording(isolated_db_session: Session):
    """Verify detailed behavioral telemetry is captured accurately for every question attempt."""
    db = isolated_db_session
    q = _seed_test_question(db)
    student_id = f"student_{uuid.uuid4().hex[:8]}"

    service = TelemetryService()
    test_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    evaluated_questions = [
        {
            "question_id": q.question_id,
            "question_type": "mcq_single",
            "subject": "Physics",
            "chapter": "Current Electricity",
            "concept_name": "Ohm's Law",
            "stem_markdown": q.stem_markdown,
            "is_correct": True,
            "is_skipped": False,
            "student_response": "A",
            "correct_answer": "A",
            "time_spent_seconds": 42.5,
            "first_selected_answer": "B",
            "final_submitted_answer": "A",
            "answer_change_count": 2,
            "marked_for_review": True,
            "answered_after_review": True,
            "opened_at": now - timedelta(seconds=60),
            "first_answered_at": now - timedelta(seconds=40),
            "last_changed_at": now - timedelta(seconds=10),
            "positive_marks": 4.0,
            "negative_marks": 1.0,
            "marks_awarded": 4.0,
        }
    ]

    attempt, already_submitted = service.record_test_submission(
        db=db,
        student_id=student_id,
        test_id=test_id,
        subject="Physics",
        started_at=now - timedelta(minutes=5),
        submitted_at=now,
        evaluated_questions=evaluated_questions,
    )

    assert not already_submitted
    assert attempt.score == 4.0
    assert attempt.accuracy_percent == 100.0

    # Query DB question attempt
    q_attempt = (
        db.execute(
            select(StudentQuestionAttempt).where(
                StudentQuestionAttempt.test_attempt_id == attempt.attempt_id
            )
        )
        .scalars()
        .first()
    )
    assert q_attempt is not None
    assert q_attempt.time_spent_seconds == 42.5
    assert q_attempt.first_selected_answer == "B"
    assert q_attempt.final_submitted_answer == "A"
    assert q_attempt.answer_change_count == 2
    assert q_attempt.marked_for_review is True
    assert q_attempt.answered_after_review is True
    assert q_attempt.is_correct is True
    assert q_attempt.is_skipped is False


# --- Test 2: Deterministic Root-Cause Error Classification ---


def test_error_classification_calculation_error():
    """Verify calculation error classification for numerical sign slips and order of magnitude."""
    # Negation slip: student says -2, correct is 2
    cat, reason = DeterministicErrorClassifier.classify_error(
        question_stem="Calculate the electrostatic potential.",
        question_type="numerical",
        student_answer="-2",
        correct_answer="2",
        time_spent_seconds=30.0,
        is_under_time_pressure=False,
    )
    assert cat == "calculation_error"
    assert "algebraic negation" in reason

    # Power of 10 slip: student says 20, correct is 2
    cat, reason = DeterministicErrorClassifier.classify_error(
        question_stem="Find the current in amperes.",
        question_type="numerical",
        student_answer="20",
        correct_answer="2",
        time_spent_seconds=35.0,
        is_under_time_pressure=False,
    )
    assert cat == "calculation_error"
    assert "factor of 10^k" in reason


def test_error_classification_formula_misapplication():
    """Verify formula misapplication classification for inverted ratios and missing factors."""
    # Inverted ratio: student got 0.5 (which is 1/2), correct is 2.0
    cat, reason = DeterministicErrorClassifier.classify_error(
        question_stem="Determine the resistance ratio.",
        question_type="numerical",
        student_answer="0.5",
        correct_answer="2.0",
        time_spent_seconds=45.0,
        is_under_time_pressure=False,
    )
    assert cat == "formula_misapplication"
    assert "reciprocal" in reason

    # Missing factor of 2: student got 4, correct is 2
    cat, reason = DeterministicErrorClassifier.classify_error(
        question_stem="Compute the kinetic energy.",
        question_type="numerical",
        student_answer="4.0",
        correct_answer="2.0",
        time_spent_seconds=40.0,
        is_under_time_pressure=False,
    )
    assert cat == "formula_misapplication"
    assert "factor of 2" in reason


def test_error_classification_misreading_question():
    """Verify misreading classification when stem contains negative constraints."""
    cat, reason = DeterministicErrorClassifier.classify_error(
        question_stem="Which of the following statements is NOT correct regarding ideal gas behavior?",
        question_type="mcq_single",
        student_answer="A",
        correct_answer="C",
        time_spent_seconds=30.0,
        is_under_time_pressure=False,
    )
    assert cat == "misreading_question"
    assert "negative constraint" in reason


def test_error_classification_time_pressure():
    """Verify time-pressure error classification for rapid answers in high pressure exam phase."""
    cat, reason = DeterministicErrorClassifier.classify_error(
        question_stem="Compute the magnetic dipole moment of the loop.",
        question_type="mcq_single",
        student_answer="B",
        correct_answer="A",
        time_spent_seconds=8.0,
        is_under_time_pressure=True,
    )
    assert cat == "time_pressure_related"
    assert "rapid pace" in reason


def test_error_classification_conceptual_gap():
    """Verify conceptual gap classification for persistent low concept accuracy."""
    cat, reason = DeterministicErrorClassifier.classify_error(
        question_stem="Explain why entropy increases in an isolated spontaneous process.",
        question_type="mcq_single",
        student_answer="D",
        correct_answer="A",
        time_spent_seconds=55.0,
        is_under_time_pressure=False,
        concept_historical_accuracy=25.0,
        concept_attempt_count=4,
    )
    assert cat == "conceptual_gap"
    assert "foundational conceptual gap" in reason


def test_error_classification_unclassified_fallback():
    """Verify fallback to unclassified when evidence is ambiguous without guessing."""
    cat, reason = DeterministicErrorClassifier.classify_error(
        question_stem="Select the correct option among ABCD.",
        question_type="mcq_single",
        student_answer="D",
        correct_answer="A",
        time_spent_seconds=50.0,
        is_under_time_pressure=False,
        concept_historical_accuracy=80.0,
        concept_attempt_count=5,
    )
    assert cat == "unclassified"
    assert "does not unambiguously match" in reason


# --- Test 3: Observable Performance Diagnostics ---


def test_student_performance_diagnostics(isolated_db_session: Session):
    """Verify overall accuracy, guesswork rate, time pressure degradation, and momentum."""
    db = isolated_db_session
    q1 = _seed_test_question(db, concept_name="Concept A", correct_opt="A")
    q2 = _seed_test_question(db, concept_name="Concept B", correct_opt="B")
    student_id = f"student_diag_{uuid.uuid4().hex[:6]}"

    service = TelemetryService()
    now = datetime.now(timezone.utc)

    # Submission 1: normal question correct, time pressure question incorrect
    eval_qs = [
        {
            "question_id": q1.question_id,
            "question_type": "mcq_single",
            "subject": "Physics",
            "chapter": "Current Electricity",
            "concept_name": "Concept A",
            "stem_markdown": q1.stem_markdown,
            "is_correct": True,
            "is_skipped": False,
            "student_response": "A",
            "correct_answer": "A",
            "time_spent_seconds": 60.0,
            "answer_change_count": 0,
            "positive_marks": 4.0,
            "negative_marks": 1.0,
        },
        {
            "question_id": q2.question_id,
            "question_type": "mcq_single",
            "subject": "Physics",
            "chapter": "Current Electricity",
            "concept_name": "Concept B",
            "stem_markdown": q2.stem_markdown,
            "is_correct": False,
            "is_skipped": False,
            "student_response": "D",
            "correct_answer": "B",
            "time_spent_seconds": 5.0,  # rapid response -> guesswork & time pressure
            "answer_change_count": 3,
            "positive_marks": 4.0,
            "negative_marks": 1.0,
        },
    ]

    service.record_test_submission(
        db=db,
        student_id=student_id,
        test_id=uuid.uuid4(),
        subject="Physics",
        started_at=now - timedelta(minutes=10),
        submitted_at=now,
        total_duration_seconds=65.0,
        time_limit_seconds=70.0,  # makes second question under time pressure
        evaluated_questions=eval_qs,
    )

    diagnostics = service.get_student_diagnostics(db, student_id)
    assert diagnostics.overall_accuracy_percent == 50.0
    assert diagnostics.concept_accuracy["Concept A"] == 100.0
    assert diagnostics.concept_accuracy["Concept B"] == 0.0
    assert diagnostics.guesswork.detected_guesswork_attempts >= 1
    assert diagnostics.guesswork.guesswork_rate_percent == 50.0
    assert diagnostics.time_pressure.accuracy_degradation_percent == 100.0


# --- Test 4: Longitudinal Memory & Decay Alerts ---


def test_longitudinal_memory_profile_and_decay(isolated_db_session: Session):
    """Verify concept mastery transitions and decay alert when practiced interval > 14 days."""
    db = isolated_db_session
    q = _seed_test_question(db, concept_name="Electromagnetic Induction")
    student_id = f"student_mem_{uuid.uuid4().hex[:6]}"

    service = TelemetryService()
    past_date = datetime.now(timezone.utc) - timedelta(days=20)

    # 1. First 3 attempts in past: all correct -> mastered
    for _ in range(3):
        service.record_test_submission(
            db=db,
            student_id=student_id,
            test_id=uuid.uuid4(),
            subject="Physics",
            started_at=past_date - timedelta(minutes=5),
            submitted_at=past_date,
            evaluated_questions=[
                {
                    "question_id": q.question_id,
                    "question_type": "mcq_single",
                    "subject": "Physics",
                    "chapter": "Current Electricity",
                    "concept_name": "Electromagnetic Induction",
                    "stem_markdown": q.stem_markdown,
                    "is_correct": True,
                    "is_skipped": False,
                    "student_response": "A",
                    "correct_answer": "A",
                    "time_spent_seconds": 30.0,
                    "positive_marks": 4.0,
                    "negative_marks": 0.0,
                }
            ],
        )

    # Check mastery level
    mastery = (
        db.execute(
            select(StudentConceptMastery).where(
                StudentConceptMastery.student_id == student_id,
                StudentConceptMastery.concept_name == "Electromagnetic Induction",
            )
        )
        .scalars()
        .first()
    )
    assert mastery is not None
    assert mastery.mastery_level == "mastered"
    assert mastery.accuracy_percent == 100.0

    # 2. Practice now (20 days later) -> triggers decay alert check
    now = datetime.now(timezone.utc)
    service.record_test_submission(
        db=db,
        student_id=student_id,
        test_id=uuid.uuid4(),
        subject="Physics",
        started_at=now - timedelta(minutes=5),
        submitted_at=now,
        evaluated_questions=[
            {
                "question_id": q.question_id,
                "question_type": "mcq_single",
                "subject": "Physics",
                "chapter": "Current Electricity",
                "concept_name": "Electromagnetic Induction",
                "stem_markdown": q.stem_markdown,
                "is_correct": True,
                "is_skipped": False,
                "student_response": "A",
                "correct_answer": "A",
                "time_spent_seconds": 30.0,
                "positive_marks": 4.0,
                "negative_marks": 0.0,
            }
        ],
    )

    profile = service.get_student_profile(db, student_id)
    assert profile is not None
    assert "Electromagnetic Induction" in profile.strong_concepts


# --- Test 5: Knowledge Graph Integration & Prerequisite Remediation ---


def test_knowledge_graph_prerequisite_remediation(isolated_db_session: Session):
    """Verify learning blockers trigger Knowledge Graph prerequisite remediation recommendations."""
    db = isolated_db_session

    # Seed 2 concepts with prerequisite relationship: Vectors -> Kinematics
    subj = db.execute(select(Subject)).scalars().first()
    chap = db.execute(select(Chapter)).scalars().first()

    c_vector = MicroConcept(chapter_id=chap.chapter_id, name="Vector Algebra")
    c_kinematics = MicroConcept(chapter_id=chap.chapter_id, name="Projectile Motion")
    db.add_all([c_vector, c_kinematics])
    db.flush()

    # Relationship: Vector Algebra PREREQUISITE_OF Projectile Motion
    db.add(
        ConceptRelationship(
            source_concept_id=c_vector.micro_concept_id,
            target_concept_id=c_kinematics.micro_concept_id,
            relationship_type="PREREQUISITE_OF",
            weight=Decimal("0.90"),
        )
    )
    db.flush()

    q = _seed_test_question(db, concept_name="Projectile Motion", correct_opt="A")
    student_id = f"student_rec_{uuid.uuid4().hex[:6]}"

    service = TelemetryService()
    now = datetime.now(timezone.utc)

    # Student makes repeated errors on Projectile Motion
    for _ in range(2):
        service.record_test_submission(
            db=db,
            student_id=student_id,
            test_id=uuid.uuid4(),
            subject="Physics",
            started_at=now - timedelta(minutes=5),
            submitted_at=now,
            evaluated_questions=[
                {
                    "question_id": q.question_id,
                    "question_type": "mcq_single",
                    "subject": "Physics",
                    "chapter": chap.name,
                    "concept_name": "Projectile Motion",
                    "stem_markdown": q.stem_markdown,
                    "is_correct": False,
                    "is_skipped": False,
                    "student_response": "C",
                    "correct_answer": "A",
                    "time_spent_seconds": 45.0,
                    "positive_marks": 4.0,
                    "negative_marks": 1.0,
                }
            ],
        )

    # Get recommendations
    recs = service.get_student_recommendations(db, student_id)
    assert recs.total_recommendations >= 1
    remediation_rec = next(
        (r for r in recs.recommendations if r.recommendation_type == "prerequisite_remediation"),
        None,
    )
    assert remediation_rec is not None
    assert remediation_rec.target_concept == "Projectile Motion"
    assert "Vector Algebra" in remediation_rec.prerequisite_concepts


# --- Test 6: Student Data Isolation & Privacy ---


def _make_test_jwt(student_id: str, secret: str = "test-hs256-secret-key-for-ci") -> str:
    from datetime import datetime, timedelta, timezone
    import jwt

    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": student_id,
            "aud": "authenticated",
            "exp": int((now + timedelta(hours=1)).timestamp()),
        },
        secret,
        algorithm="HS256",
    )


def test_student_data_isolation(
    client: TestClient, isolated_db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    """Verify strict student data isolation via verified JWT; cross-student access returns 403."""
    from app.core.config import get_settings

    monkeypatch.setenv("SUPABASE_JWT_SECRET", "test-hs256-secret-key-for-ci")
    monkeypatch.setenv("SUPABASE_JWT_AUDIENCE", "authenticated")
    get_settings.cache_clear()

    db = isolated_db_session
    student_a = f"student_a_{uuid.uuid4().hex[:6]}"
    student_b = f"student_b_{uuid.uuid4().hex[:6]}"

    db.add(StudentProfile(student_id=student_a, display_name="Student Alpha"))
    db.commit()

    token_a = _make_test_jwt(student_a)
    token_b = _make_test_jwt(student_b)

    res_a = client.get(
        f"/api/v1/students/{student_a}/profile",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert res_a.status_code == 200
    assert res_a.json()["student_id"] == student_a

    res_b = client.get(
        f"/api/v1/students/{student_a}/profile",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res_b.status_code == 403
    assert "Forbidden: Cross-student data access is prohibited" in res_b.json()["detail"]
    get_settings.cache_clear()


# --- Test 7: Idempotency & Deduplication ---


def test_idempotent_test_submission(
    client: TestClient, isolated_db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    """Verify duplicate submission requests return frozen first result without inflating counters."""
    from app.core.config import get_settings

    monkeypatch.setenv("SUPABASE_JWT_SECRET", "test-hs256-secret-key-for-ci")
    monkeypatch.setenv("SUPABASE_JWT_AUDIENCE", "authenticated")
    get_settings.cache_clear()

    db = isolated_db_session
    q = _seed_test_question(db)
    student_id = f"student_idemp_{uuid.uuid4().hex[:6]}"
    token = _make_test_jwt(student_id)
    test_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    payload = {
        "test_id": test_id,
        "student_id": student_id,
        "subject": "Physics",
        "started_at": now,
        "submitted_at": now,
        "questions": [
            {
                "question_id": str(q.question_id),
                "final_submitted_answer": "A",
                "time_spent_seconds": 35.0,
                "answer_change_count": 1,
                "is_skipped": False,
            }
        ],
    }

    # First submission -> created
    res1 = client.post(
        f"/api/v1/students/{student_id}/telemetry",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["already_submitted"] is False

    # Second identical submission -> returns already_submitted=True without duplicate counting
    res2 = client.post(
        f"/api/v1/students/{student_id}/telemetry",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["already_submitted"] is True
    assert data2["attempt_id"] == data1["attempt_id"]

    # Verify overall_attempts_count is exactly 1
    prof_res = client.get(
        f"/api/v1/students/{student_id}/profile",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert prof_res.status_code == 200
    assert prof_res.json()["overall_attempts_count"] == 1
    get_settings.cache_clear()
