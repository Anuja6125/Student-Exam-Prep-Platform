"""Comprehensive tests for SEPP Phase 2 Step 3: Dynamic Mock Generation Agent.

Covers:
1. Blueprint loading and validation (JEE Main, NEET, Subject, Chapter).
2. Blueprint mock test generation with section structure, timing, and negative marking.
3. Verified-only safety gate (rejection of unverified/auto-validated, insufficient pool warnings).
4. Section-wise scoring and idempotent submission evaluation.
5. Synthetic Twin question generation and independent CriticSolverAgent verification gate.
6. Deliberately corrupt synthetic question rejection by Critic.
7. Adaptive quiz generation and Knowledge Graph prerequisite remediation traversal.
"""

from __future__ import annotations

from collections.abc import Generator
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
import pytest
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
    QuestionMicroConcept,
    QuestionOption,
    StorageSource,
    StoredFile,
    Subject,
    Topic,
)
from app.schemas.mock_test import (
    AdaptiveQuizGenerateRequest,
    MockTestGenerateBlueprintRequest,
    MockTestSubmitRequest,
    SyntheticTwinGenerateRequest,
)
from app.services.blueprint_service import (
    AUTHENTIC_BLUEPRINTS,
    get_blueprint,
    list_available_blueprints,
    make_chapter_diagnostic_blueprint,
    make_jee_subject_blueprint,
)
from app.services.synthetic_twin_generator import SyntheticTwinGenerator


@pytest.fixture()
def isolated_db_session() -> Generator[Session, None, None]:
    """Transactional session rolled back automatically after each test."""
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


def _seed_verified_questions(
    db: Session,
    subject_name: str,
    subject_code: str,
    chapter_name: str,
    concept_names: list[str],
    count: int = 5,
    status: str = "verified",
    q_type: str = "mcq_single",
) -> list[Question]:
    from sqlalchemy import select

    cat = db.execute(select(ExamCategory)).scalars().first()
    if cat is None:
        cat = ExamCategory(code=f"cat-{uuid.uuid4().hex[:6]}", display_name="Mock Category")
        db.add(cat)
        db.flush()

    exam = Exam(
        category_id=cat.category_id,
        code=f"exam-{uuid.uuid4().hex[:6]}",
        name="Mock JEE Test Exam",
        conducting_body="NTA",
    )
    db.add(exam)
    db.flush()

    subj = db.execute(select(Subject).where(Subject.code == subject_code)).scalar_one_or_none()
    if subj is None:
        subj = Subject(code=subject_code, name=subject_name)
        db.add(subj)
        db.flush()

    chap = db.execute(
        select(Chapter).where(Chapter.subject_id == subj.subject_id, Chapter.name == chapter_name)
    ).scalar_one_or_none()
    if chap is None:
        chap = Chapter(subject_id=subj.subject_id, name=chapter_name)
        db.add(chap)
        db.flush()

    topic = Topic(chapter_id=chap.chapter_id, name=f"{chapter_name} Topic 1")
    db.add(topic)
    db.flush()

    concept_objs: list[MicroConcept] = []
    for cname in concept_names:
        c = MicroConcept(chapter_id=chap.chapter_id, topic_id=topic.topic_id, name=cname)
        db.add(c)
        concept_objs.append(c)
    db.flush()

    src = StorageSource(
        source_name=f"src-{uuid.uuid4().hex[:6]}", source_type="pdf", original_filename="paper.pdf"
    )
    db.add(src)
    db.flush()

    sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="mock-datalake",
        s3_key=f"raw/{uuid.uuid4().hex}.pdf",
        storage_layer="raw",
        original_filename="paper.pdf",
        sha256_checksum=uuid.uuid4().hex * 2,
    )
    db.add(sf)
    db.flush()

    es = ExamSession(exam_id=exam.exam_id, exam_year=2024, exam_stage="paper-1")
    db.add(es)
    db.flush()

    paper = ExamPaper(
        session_id=es.session_id,
        raw_file_id=sf.file_id,
        paper_code=f"JEE-{uuid.uuid4().hex[:4]}",
        title="Mock Paper",
        primary_language="en",
    )
    db.add(paper)
    db.flush()

    sec = PaperSection(
        paper_id=paper.paper_id,
        section_name="Section A",
        section_order=1,
        positive_marks=Decimal("4.00"),
        negative_marks=Decimal("1.00"),
    )
    db.add(sec)
    db.flush()

    ak = AnswerKey(paper_id=paper.paper_id, source_file_id=sf.file_id, key_type="final", is_canonical=True)
    db.add(ak)
    db.flush()

    created_questions: list[Question] = []
    for i in range(count):
        q = Question(
            subject_id=subj.subject_id,
            chapter_id=chap.chapter_id,
            question_type=q_type,
            stem_markdown=f"Stem for {subject_name} {chapter_name} Q{i+1}: What is the force?",
            validation_status=status,
            validation_issues=[] if status == "verified" else [{"critic_verification": {"verification_status": "unverified"}}],
            answer_payload={"correct_option_labels": ["A"]} if q_type == "mcq_single" else {"numerical": {"exact_value": 42.0}},
            content_hash=uuid.uuid4().hex * 2,
            raw_file_id=sf.file_id,
        )
        db.add(q)
        db.flush()

        pq = PaperQuestion(
            paper_id=paper.paper_id,
            section_id=sec.section_id,
            question_id=q.question_id,
            question_number=str(i + 1),
            display_order=i + 1,
        )
        db.add(pq)

        if q_type == "mcq_single":
            for label, is_corr in [("A", True), ("B", False), ("C", False), ("D", False)]:
                opt = QuestionOption(
                    question_id=q.question_id,
                    option_label=label,
                    option_text=f"Option {label} for Q{i+1}",
                    is_correct=is_corr,
                    display_order=ord(label) - ord("A") + 1,
                )
                db.add(opt)

        ake = AnswerKeyEntry(
            answer_key_id=ak.answer_key_id,
            question_id=q.question_id,
            correct_option_labels=["A"] if q_type == "mcq_single" else None,
            numerical_answer={"exact_value": 42.0} if q_type == "numerical" else None,
            is_dropped=False,
        )
        db.add(ake)

        if concept_objs:
            qmc = QuestionMicroConcept(
                question_id=q.question_id,
                micro_concept_id=concept_objs[i % len(concept_objs)].micro_concept_id,
            )
            db.add(qmc)

        created_questions.append(q)

    db.flush()
    return created_questions


def test_blueprint_registry_and_definitions():
    """Verify official and customized blueprints are well-formed and conform to NTA standards."""
    blueprints = list_available_blueprints()
    assert len(blueprints) >= 4
    bp_ids = {b["blueprint_id"] for b in blueprints}
    assert "jee_main_full" in bp_ids
    assert "neet_ug_full" in bp_ids
    assert "jee_main_physics" in bp_ids

    jee_full = get_blueprint("jee_main_full")
    assert jee_full is not None
    assert jee_full.total_questions == 75
    assert jee_full.total_marks == 300.0
    assert jee_full.duration_minutes == 180
    assert len(jee_full.sections) == 6  # 3 subjects x 2 sections (MCQ + Numerical)

    neet_full = get_blueprint("neet_ug_full")
    assert neet_full is not None
    assert neet_full.total_questions == 180
    assert neet_full.total_marks == 720.0


def test_blueprint_api_endpoint(isolated_db_session: Session):
    """Verify `GET /api/v1/mock-tests/blueprints` returns all registered blueprints."""
    app.dependency_overrides[get_db] = lambda: isolated_db_session
    client = TestClient(app)
    try:
        resp = client.get("/api/v1/mock-tests/blueprints")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_blueprints"] >= 4
        assert any(b["blueprint_id"] == "jee_main_full" for b in data["blueprints"])
    finally:
        app.dependency_overrides.clear()


def test_generate_blueprint_with_verified_questions(isolated_db_session: Session):
    """Verify blueprint mock generation correctly partitions sections and applies marks."""
    # Seed 3 verified Physics MCQs
    _seed_verified_questions(
        isolated_db_session,
        subject_name="Physics",
        subject_code="PHYS_BP_1",
        chapter_name="Current Electricity",
        concept_names=["Ohm's Law"],
        count=3,
        status="verified",
        q_type="mcq_single",
    )

    app.dependency_overrides[get_db] = lambda: isolated_db_session
    client = TestClient(app)
    try:
        payload = {
            "blueprint_id": "jee_main_physics",
            "subject": "Physics",
        }
        resp = client.post("/api/v1/mock-tests/generate-blueprint", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert "jee_main_physics" in data["blueprint_id"]
        assert len(data["sections"]) == 2  # Section A (MCQs) and Section B (Numerical)
        assert data["question_count"] >= 3  # Verified questions included
        assert data["coverage_warning"] is not None  # Pool warning returned, not silent substitution
        assert "verified question(s) available in pool" in data["coverage_warning"]

        # Questions should carry section info
        for q in data["questions"]:
            assert q["section_id"] is not None
            assert q["positive_marks"] == 4.0
            assert q["negative_marks"] == 1.0
    finally:
        app.dependency_overrides.clear()


def test_verified_only_safety_gate_excludes_unverified(isolated_db_session: Session):
    """Verify that unverified or auto_validated questions are NEVER included in mock tests."""
    # Seed 5 unverified questions in an isolated subject with zero verified questions
    _seed_verified_questions(
        isolated_db_session,
        subject_name="Astrophysics",
        subject_code="ASTRO_UNVER",
        chapter_name="Cosmology",
        concept_names=["Dark Matter"],
        count=5,
        status="unverified",
        q_type="mcq_single",
    )

    app.dependency_overrides[get_db] = lambda: isolated_db_session
    client = TestClient(app)
    try:
        payload = {
            "blueprint_id": "jee_main_physics",
            "subject": "Astrophysics",
        }
        resp = client.post("/api/v1/mock-tests/generate-blueprint", json=payload)
        # Should raise 400 Insufficient verified question pool without substituting unverified!
        assert resp.status_code == 400
        detail = resp.json()["detail"]
        assert "Insufficient verified question pool" in detail
        assert "Unverified questions will NOT be silently substituted" in detail
    finally:
        app.dependency_overrides.clear()


def test_section_wise_scoring_and_evaluation(isolated_db_session: Session):
    """Verify section-wise score breakdown and idempotent submission."""
    qs = _seed_verified_questions(
        isolated_db_session,
        subject_name="Biophysics",
        subject_code="BIOPHYS_SCORING",
        chapter_name="Biomechanics",
        concept_names=["Elasticity"],
        count=2,
        status="verified",
        q_type="mcq_single",
    )

    app.dependency_overrides[get_db] = lambda: isolated_db_session
    client = TestClient(app)
    try:
        # Generate test for Biophysics
        gen_resp = client.post(
            "/api/v1/mock-tests/generate-blueprint",
            json={"blueprint_id": "jee_main_physics", "subject": "Biophysics"},
        )
        assert gen_resp.status_code == 200
        test_id = gen_resp.json()["test_id"]
        q_list = gen_resp.json()["questions"]
        assert len(q_list) == 2

        # Submit response: Q1 correct ("A"), Q2 incorrect ("B")
        submit_payload = {
            "responses": [
                {"question_id": q_list[0]["question_id"], "selected_options": ["A"]},
                {"question_id": q_list[1]["question_id"], "selected_options": ["B"]},
            ]
        }
        sub_resp = client.post(f"/api/v1/mock-tests/{test_id}/submit", json=submit_payload)
        assert sub_resp.status_code == 200
        result = sub_resp.json()

        # Score: +4 for Q1, -1 for Q2 = 3.0
        assert result["score"] == 3.0
        assert result["max_score"] == 8.0
        assert result["correct_count"] == 1
        assert result["incorrect_count"] == 1
        assert result["attempted_count"] == 2
        assert result["accuracy_percent"] == 50.0

        # Section feedback breakdown
        assert len(result["section_feedback"]) >= 1
        sec_fb = result["section_feedback"][0]
        assert sec_fb["score"] == 3.0
        assert sec_fb["correct_count"] == 1
        assert sec_fb["incorrect_count"] == 1

        # Idempotency check: repeat submission returns identical frozen result with already_submitted=True
        repeat_resp = client.post(f"/api/v1/mock-tests/{test_id}/submit", json=submit_payload)
        assert repeat_resp.status_code == 200
        assert repeat_resp.json()["already_submitted"] is True
        assert repeat_resp.json()["score"] == 3.0
    finally:
        app.dependency_overrides.clear()


def test_synthetic_twin_generator_valid_passes_critic():
    """Verify that a concept-preserving variation with correct physics passes CriticSolverAgent."""
    generator = SyntheticTwinGenerator()
    stem = "A straight wire of length 0.5 m carrying a current of 2 A is placed inside a uniform magnetic field of 0.02 T."
    result = generator.generate_synthetic_twin(
        original_stem=stem,
        question_type="mcq_single",
        concept_name="Magnetic Force on Current-Carrying Conductor",
        subject="Physics",
        deliberately_corrupt_answer=False,
    )

    assert result.is_verified is True
    assert result.status == "verified"
    assert result.synthetic_question is not None
    assert result.critic_verification is not None
    assert result.critic_verification.answers_match is True
    assert result.rejection_reason is None


def test_synthetic_twin_corrupt_rejected_by_critic():
    """Verify that a synthetic twin with a deliberately corrupted answer is REJECTED by Critic."""
    generator = SyntheticTwinGenerator()
    stem = "A straight wire of length 0.5 m carrying a current of 2 A is placed inside a uniform magnetic field."
    result = generator.generate_synthetic_twin(
        original_stem=stem,
        question_type="mcq_single",
        concept_name="Lorentz Force",
        subject="Physics",
        deliberately_corrupt_answer=True,
    )

    assert result.is_verified is False
    assert result.status == "rejected_by_critic"
    assert result.rejection_reason is not None
    # Must NOT have been marked verified
    assert result.synthetic_question.get("validation_status") != "verified"


def test_synthetic_twin_api_endpoint(monkeypatch: pytest.MonkeyPatch):
    """Verify `POST /api/v1/mock-tests/synthetic-twin` endpoint returns verified and rejected states."""
    from app.core.config import get_settings

    test_admin_key = "test-only-synthetic-twin-admin-key"
    monkeypatch.setenv("ADMIN_API_KEY", test_admin_key)
    get_settings.cache_clear()

    try:
        client = TestClient(app)
        headers = {"X-Admin-Key": test_admin_key}

        # 1. Valid test
        req_valid = {
            "stem": "A straight wire of length 0.5 m carrying 2 A in 0.02 T magnetic field.",
            "concept_name": "Magnetic Force",
            "subject": "Physics",
            "deliberately_corrupt_answer": False,
        }
        resp1 = client.post("/api/v1/mock-tests/synthetic-twin", json=req_valid, headers=headers)
        assert resp1.status_code == 200
        data1 = resp1.json()
        assert data1["is_verified"] is True
        assert data1["status"] == "verified"

        # 2. Corrupted test
        req_corrupt = {
            "stem": "A straight wire of length 0.5 m carrying 2 A in 0.02 T magnetic field.",
            "concept_name": "Magnetic Force",
            "subject": "Physics",
            "deliberately_corrupt_answer": True,
        }
        resp2 = client.post("/api/v1/mock-tests/synthetic-twin", json=req_corrupt, headers=headers)
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["is_verified"] is False
        assert data2["status"] == "rejected_by_critic"
    finally:
        get_settings.cache_clear()


def test_adaptive_quiz_with_prerequisite_remediation(isolated_db_session: Session):
    """Verify adaptive quiz traverses Knowledge Graph prerequisites when remediation_mode is enabled."""
    from sqlalchemy import select

    # Seed subject and chapter
    subj = Subject(code=f"PHYS_ADAPT_{uuid.uuid4().hex[:4]}", name="Physics")
    isolated_db_session.add(subj)
    isolated_db_session.flush()

    chap = Chapter(subject_id=subj.subject_id, name="Electrodynamics")
    isolated_db_session.add(chap)
    isolated_db_session.flush()

    topic = Topic(chapter_id=chap.chapter_id, name="Circuits")
    isolated_db_session.add(topic)
    isolated_db_session.flush()

    # Concepts: Foundational Ohm's Law -> Target Kirchhoff's Laws
    c_prereq = MicroConcept(chapter_id=chap.chapter_id, topic_id=topic.topic_id, name="Ohm's Law Foundational")
    c_target = MicroConcept(chapter_id=chap.chapter_id, topic_id=topic.topic_id, name="Kirchhoff's Laws Advanced")
    isolated_db_session.add_all([c_prereq, c_target])
    isolated_db_session.flush()

    # Prerequisite relationship: Ohm's Law is PREREQUISITE_OF Kirchhoff's Laws
    prereq_rel = ConceptRelationship(
        source_concept_id=c_prereq.micro_concept_id,
        target_concept_id=c_target.micro_concept_id,
        relationship_type="prerequisite_of",
        weight=Decimal("1.00"),
    )
    isolated_db_session.add(prereq_rel)
    isolated_db_session.flush()

    # Source storage and paper setup
    src = StorageSource(
        source_name=f"src-{uuid.uuid4().hex[:6]}", source_type="pdf", original_filename="adapt.pdf"
    )
    isolated_db_session.add(src)
    isolated_db_session.flush()

    sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="mock-datalake",
        s3_key=f"raw/{uuid.uuid4().hex}.pdf",
        storage_layer="raw",
        original_filename="adapt.pdf",
        sha256_checksum=uuid.uuid4().hex * 2,
    )
    isolated_db_session.add(sf)
    isolated_db_session.flush()

    # Seed verified questions testing both concepts
    q1 = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type="mcq_single",
        stem_markdown="Question on Ohm's Law",
        validation_status="verified",
        validation_issues=[],
        answer_payload={"correct_option_labels": ["A"]},
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=sf.file_id,
    )
    q2 = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type="mcq_single",
        stem_markdown="Question on Kirchhoff's Laws",
        validation_status="verified",
        validation_issues=[],
        answer_payload={"correct_option_labels": ["B"]},
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=sf.file_id,
    )
    isolated_db_session.add_all([q1, q2])
    isolated_db_session.flush()

    # Add options and canonical answer key entries
    cat = isolated_db_session.execute(select(ExamCategory)).scalars().first()
    exam = Exam(category_id=cat.category_id, code=f"exam-{uuid.uuid4().hex[:6]}", name="Exam", conducting_body="NTA")
    isolated_db_session.add(exam)
    isolated_db_session.flush()
    es = ExamSession(exam_id=exam.exam_id, exam_year=2024, exam_stage="main")
    isolated_db_session.add(es)
    isolated_db_session.flush()
    paper = ExamPaper(
        session_id=es.session_id,
        raw_file_id=sf.file_id,
        paper_code=f"P-{uuid.uuid4().hex[:4]}",
        title="Mock Paper",
        primary_language="en",
    )
    isolated_db_session.add(paper)
    isolated_db_session.flush()
    sec = PaperSection(
        paper_id=paper.paper_id,
        section_name="Section A",
        section_order=1,
        positive_marks=Decimal("4.00"),
        negative_marks=Decimal("1.00"),
    )
    isolated_db_session.add(sec)
    isolated_db_session.flush()

    ak = AnswerKey(paper_id=paper.paper_id, source_file_id=sf.file_id, key_type="final", is_canonical=True)
    isolated_db_session.add(ak)
    isolated_db_session.flush()

    for idx, (q, corr) in enumerate([(q1, "A"), (q2, "B")], start=1):
        isolated_db_session.add(
            PaperQuestion(
                paper_id=paper.paper_id,
                section_id=sec.section_id,
                question_id=q.question_id,
                question_number=str(idx),
                display_order=idx,
            )
        )
        for opt_lbl in ["A", "B", "C", "D"]:
            isolated_db_session.add(
                QuestionOption(
                    question_id=q.question_id,
                    option_label=opt_lbl,
                    option_text=f"Text {opt_lbl}",
                    is_correct=(opt_lbl == corr),
                    display_order=ord(opt_lbl) - ord("A") + 1,
                )
            )
        isolated_db_session.add(
            AnswerKeyEntry(
                answer_key_id=ak.answer_key_id,
                question_id=q.question_id,
                correct_option_labels=[corr],
                is_dropped=False,
            )
        )
    # Map concepts to questions
    isolated_db_session.add(QuestionMicroConcept(question_id=q1.question_id, micro_concept_id=c_prereq.micro_concept_id))
    isolated_db_session.add(QuestionMicroConcept(question_id=q2.question_id, micro_concept_id=c_target.micro_concept_id))
    isolated_db_session.flush()

    # Run adaptive quiz request with remediation_mode=True targeting Kirchhoff's Laws
    app.dependency_overrides[get_db] = lambda: isolated_db_session
    client = TestClient(app)
    try:
        payload = {
            "subject": "Physics",
            "weak_concept_names": ["Kirchhoff's Laws Advanced"],
            "remediation_mode": True,
            "question_count": 2,
        }
        resp = client.post("/api/v1/mock-tests/adaptive-quiz", json=payload)
        assert resp.status_code == 200
        data = resp.json()

        plan = data["adaptive_plan"]
        assert plan["is_remediation"] is True
        # Prerequisite bridge for Ohm's Law should have been traversed and included!
        assert any("Ohm's Law Foundational" in bridge for bridge in plan["prerequisite_bridges_used"])
        assert len(data["session"]["questions"]) >= 1
    finally:
        app.dependency_overrides.clear()
