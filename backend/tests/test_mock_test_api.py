"""Isolated API tests for the MVP Mock Test Engine (`/api/v1/mock-tests`)."""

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
    Exam,
    ExamCategory,
    ExamPaper,
    ExamSession,
    PaperQuestion,
    PaperSection,
    Question,
    QuestionExplanation,
    QuestionOption,
    StorageSource,
    StoredFile,
    Subject,
)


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


def _create_base_paper_context(db: Session, subject_name: str, subject_code: str, chapter_name: str):
    from sqlalchemy import select

    cat = db.execute(select(ExamCategory)).scalars().first()
    if cat is None:
        cat = ExamCategory(code=f"cat-{uuid.uuid4().hex[:6]}", display_name="Mock Test Cat")
        db.add(cat)
        db.flush()

    exam = Exam(
        category_id=cat.category_id,
        code=f"mock-exam-{uuid.uuid4().hex[:6]}",
        name="Mock Exam",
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

    src = StorageSource(
        source_name=f"src-{uuid.uuid4().hex[:6]}", source_type="pdf", original_filename="mock.pdf"
    )
    db.add(src)
    db.flush()

    sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key=f"raw/mock/{uuid.uuid4().hex}.pdf",
        storage_layer="raw",
        original_filename="mock.pdf",
        sha256_checksum=uuid.uuid4().hex * 2,
    )
    db.add(sf)
    db.flush()

    es = ExamSession(exam_id=exam.exam_id, exam_year=2024, exam_stage="paper-1", shift_name="shift-1")
    db.add(es)
    db.flush()

    ep = ExamPaper(
        session_id=es.session_id,
        title="Mock Paper 2024",
        primary_language="en",
        raw_file_id=sf.file_id,
    )
    db.add(ep)
    db.flush()

    sec = PaperSection(
        paper_id=ep.paper_id,
        section_name="Section A",
        section_order=1,
        subject_id=subj.subject_id,
        positive_marks=Decimal("4.00"),
        negative_marks=Decimal("1.00"),
    )
    db.add(sec)
    db.flush()

    return subj, chap, sf, ep, sec


def test_live_supabase_unverified_questions_are_excluded_gracefully() -> None:
    """Existing unverified/unkeyed CBSE questions must NEVER enter a mock test."""
    unverified_cbse_qids = {
        "07a8b9c0-d1e2-4f3a-4b5c-6789abcdef01",
        "a1b2c3d4-e5f6-4a5b-8c9d-0123456789ab",
        "b2c3d4e5-f6a7-4b8c-9d0e-123456789abc",
        "c3d4e5f6-a7b8-4c9d-0e1f-23456789abcd",
        "d4e5f6a7-b8c9-4d0e-1f2a-3456789abcde",
        "e5f6a7b8-c9d0-4e1f-2a3b-456789abcdef",
        "f6a7b8c9-d0e1-4f2a-3b4c-56789abcdef0",
    }
    with TestClient(app) as client:
        avail = client.get("/api/v1/mock-tests/available")
        assert avail.status_code == 200
        data = avail.json()
        assert data["ineligible_questions"] >= 7
        assert data["ineligibility_reasons"].get("unverified_or_review_status", 0) >= 7

        # Even if Physics has verified demo questions, none of the 7 unverified rows may enter
        gen_phys = client.post(
            "/api/v1/mock-tests/generate",
            json={"subject": "Physics", "question_count": 50},
        )
        assert gen_phys.status_code == 200
        returned_qids = {q["question_id"] for q in gen_phys.json()["questions"]}
        assert unverified_cbse_qids.isdisjoint(returned_qids)

        # A chapter containing ONLY unverified questions must reject generation cleanly
        gen_unverified_only = client.post(
            "/api/v1/mock-tests/generate",
            json={"subject": "Physics", "chapter": "Electromagnetic Waves", "question_count": 5},
        )
        assert gen_unverified_only.status_code == 400
        assert "No eligible verified questions" in gen_unverified_only.json()["detail"]


def test_empty_eligible_set_in_isolated_session_returns_zero_and_400(
    isolated_db_session: Session,
) -> None:
    """An isolated subject containing only unverified questions yields 0 eligible and 400 on generate."""
    iso_subject = f"IsoEmptyMock-{uuid.uuid4().hex[:6]}"
    iso_subj_code = f"iso_empty_{uuid.uuid4().hex[:6]}"
    iso_chap = f"IsoEmptyChap-{uuid.uuid4().hex[:6]}"

    subj, chap, sf, ep, sec = _create_base_paper_context(
        isolated_db_session, iso_subject, iso_subj_code, iso_chap
    )
    unv_q = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type="mcq_single",
        stem_markdown="Unverified question in isolated empty-eligible test.",
        answer_payload={"is_dropped": False},
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=sf.file_id,
        validation_status="unverified",
    )
    isolated_db_session.add(unv_q)
    isolated_db_session.flush()
    isolated_db_session.add(
        QuestionOption(
            question_id=unv_q.question_id,
            option_label="A",
            option_text="Option A",
            is_correct=False,
            display_order=1,
        )
    )
    isolated_db_session.add(
        QuestionOption(
            question_id=unv_q.question_id,
            option_label="B",
            option_text="Option B",
            is_correct=False,
            display_order=2,
        )
    )
    isolated_db_session.add(
        PaperQuestion(
            paper_id=ep.paper_id,
            section_id=sec.section_id,
            question_id=unv_q.question_id,
            question_number="1",
            display_order=1,
        )
    )
    isolated_db_session.flush()

    app.dependency_overrides[get_db] = lambda: isolated_db_session
    try:
        with TestClient(app) as client:
            avail = client.get("/api/v1/mock-tests/available").json()
            by_subj = {s["subject"]: s for s in avail["subjects"]}
            assert by_subj[iso_subject]["total_questions"] == 1
            assert by_subj[iso_subject]["eligible_questions"] == 0

            gen = client.post(
                "/api/v1/mock-tests/generate",
                json={"subject": iso_subject, "question_count": 5},
            )
            assert gen.status_code == 400
            assert "No eligible verified questions" in gen.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_eligibility_answer_hiding_scoring_numerical_tolerance_and_idempotency(
    isolated_db_session: Session,
) -> None:
    """Verify strict eligibility, pre-submission answer hiding, MCQ+Numerical scoring, and idempotency."""
    iso_subject = f"IsoMockPhys-{uuid.uuid4().hex[:6]}"
    iso_subj_code = f"iso_phys_{uuid.uuid4().hex[:6]}"
    iso_chap = f"IsoMockOptics-{uuid.uuid4().hex[:6]}"

    subj, chap, sf, ep, sec = _create_base_paper_context(
        isolated_db_session, iso_subject, iso_subj_code, iso_chap
    )

    ak = AnswerKey(
        paper_id=ep.paper_id,
        key_type="official_final",
        is_canonical=True,
        source_file_id=sf.file_id,
    )
    isolated_db_session.add(ak)
    isolated_db_session.flush()

    # 1. Eligible verified MCQ Single (with explanation) -> +4 / -1
    q_mcq_ok = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type="mcq_single",
        stem_markdown="Verified Q1: What is the refractive index formula for critical angle?",
        answer_payload={"is_dropped": False, "correct_option_labels": ["B"]},
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=sf.file_id,
        validation_status="verified",
        validation_issues=[{"critic_verification": {"verification_status": "verified", "requires_human_review": False}}],
    )
    isolated_db_session.add(q_mcq_ok)
    isolated_db_session.flush()
    for idx, (lbl, txt, corr) in enumerate(
        [("A", "sin C", False), ("B", "1 / sin C", True), ("C", "cos C", False), ("D", "tan C", False)],
        start=1,
    ):
        isolated_db_session.add(
            QuestionOption(
                question_id=q_mcq_ok.question_id,
                option_label=lbl,
                option_text=txt,
                is_correct=corr,
                display_order=idx,
            )
        )
    isolated_db_session.add(
        QuestionExplanation(
            question_id=q_mcq_ok.question_id,
            solution_markdown="By Snell's law at critical angle, $n = 1 / \\sin C$.",
            provenance="official",
        )
    )
    isolated_db_session.add(
        PaperQuestion(
            paper_id=ep.paper_id, section_id=sec.section_id, question_id=q_mcq_ok.question_id,
            question_number="1", display_order=1,
        )
    )

    # 2. Eligible verified MCQ Multiple (+4 / -1) via canonical AnswerKeyEntry
    q_multi_ok = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type="mcq_multiple",
        stem_markdown="Verified Q2: Select all correct optical wave phenomena.",
        answer_payload={"is_dropped": False},
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=sf.file_id,
        validation_status="verified",
    )
    isolated_db_session.add(q_multi_ok)
    isolated_db_session.flush()
    for idx, (lbl, txt) in enumerate(
        [("A", "Interference"), ("B", "Gravity"), ("C", "Diffraction"), ("D", "Friction")], start=1
    ):
        isolated_db_session.add(
            QuestionOption(
                question_id=q_multi_ok.question_id,
                option_label=lbl,
                option_text=txt,
                is_correct=False,  # answer comes from canonical AnswerKeyEntry
                display_order=idx,
            )
        )
    isolated_db_session.add(
        AnswerKeyEntry(
            answer_key_id=ak.answer_key_id,
            question_id=q_multi_ok.question_id,
            is_dropped=False,
            correct_option_labels=["A", "C"],
        )
    )
    isolated_db_session.add(
        PaperQuestion(
            paper_id=ep.paper_id, section_id=sec.section_id, question_id=q_multi_ok.question_id,
            question_number="2", display_order=2,
        )
    )

    # 3. Eligible verified Numerical with tolerance range [9.8, 10.2] (+4 / 0 negative)
    q_num_ok = Question(
        subject_id=subj.subject_id,
        chapter_id=chap.chapter_id,
        question_type="numerical",
        stem_markdown="Verified Q3: Compute focal length in cm (valid range 9.8 to 10.2).",
        answer_payload={"is_dropped": False, "numerical": {"exact_value": 10.0, "min_value": 9.8, "max_value": 10.2}},
        content_hash=uuid.uuid4().hex * 2,
        raw_file_id=sf.file_id,
        validation_status="verified",
    )
    isolated_db_session.add(q_num_ok)
    isolated_db_session.flush()
    isolated_db_session.add(
        PaperQuestion(
            paper_id=ep.paper_id, section_id=sec.section_id, question_id=q_num_ok.question_id,
            question_number="3", display_order=3, positive_marks_override=Decimal("4.00"), negative_marks_override=Decimal("0.00"),
        )
    )

    # 4. Ineligible controls (MUST NEVER enter generated mock test!):
    # 4a. Unverified question even if it has options & answer
    q_unverified = Question(
        subject_id=subj.subject_id, chapter_id=chap.chapter_id, question_type="mcq_single",
        stem_markdown="Unverified question must be excluded.",
        answer_payload={"is_dropped": False, "correct_option_labels": ["A"]},
        content_hash=uuid.uuid4().hex * 2, raw_file_id=sf.file_id, validation_status="unverified",
    )
    # 4b. Verified status, but Critic flagged requires_human_review=True
    q_review = Question(
        subject_id=subj.subject_id, chapter_id=chap.chapter_id, question_type="mcq_single",
        stem_markdown="Question needing human review must be excluded.",
        answer_payload={"is_dropped": False, "correct_option_labels": ["A"]},
        content_hash=uuid.uuid4().hex * 2, raw_file_id=sf.file_id, validation_status="verified",
        validation_issues=[{"critic_verification": {"verification_status": "answer_mismatch", "requires_human_review": True}}],
    )
    # 4c. Unsupported descriptive type
    q_desc = Question(
        subject_id=subj.subject_id, chapter_id=chap.chapter_id, question_type="descriptive_short",
        stem_markdown="Explain interference briefly.",
        answer_payload={"is_dropped": False, "descriptive": {"model_answer": "Superposition."}},
        content_hash=uuid.uuid4().hex * 2, raw_file_id=sf.file_id, validation_status="verified",
    )
    for bad_q in (q_unverified, q_review, q_desc):
        isolated_db_session.add(bad_q)
        isolated_db_session.flush()
        if bad_q.question_type != "descriptive_short":
            for idx, lbl in enumerate(("A", "B"), start=1):
                isolated_db_session.add(
                    QuestionOption(
                        question_id=bad_q.question_id, option_label=lbl, option_text=f"Opt {lbl}",
                        is_correct=(lbl == "A"), display_order=idx,
                    )
                )

    isolated_db_session.flush()

    app.dependency_overrides[get_db] = lambda: isolated_db_session
    try:
        with TestClient(app) as client:
            avail = client.get("/api/v1/mock-tests/available").json()
            by_subj = {s["subject"]: s for s in avail["subjects"]}
            assert by_subj[iso_subject]["total_questions"] == 6
            assert by_subj[iso_subject]["eligible_questions"] == 3  # strictly excludes 4a, 4b, 4c!

            # Generate mock test requesting 10 (returns the 3 eligible items + notice)
            gen_res = client.post(
                "/api/v1/mock-tests/generate",
                json={"subject": iso_subject, "chapter": iso_chap, "question_count": 10},
            )
            assert gen_res.status_code == 200
            test_payload = gen_res.json()
            test_id = test_payload["test_id"]
            assert test_payload["question_count"] == 3
            assert test_payload["notice"] is not None

            # Confirm ONLY the 3 eligible questions entered and NO answers/explanations leak
            returned_ids = {q["question_id"] for q in test_payload["questions"]}
            assert returned_ids == {
                str(q_mcq_ok.question_id),
                str(q_multi_ok.question_id),
                str(q_num_ok.question_id),
            }
            raw_text = gen_res.text
            assert "is_correct" not in raw_text
            assert "explanation_markdown" not in raw_text
            assert "Snell's law" not in raw_text

            # GET /{test_id} hides answers; GET /{test_id}/results requires auth (401)
            fetch_res = client.get(f"/api/v1/mock-tests/{test_id}")
            assert fetch_res.status_code == 200
            assert "is_correct" not in fetch_res.text
            assert client.get(f"/api/v1/mock-tests/{test_id}/results").status_code == 401

            # Unauthenticated submit must be rejected with 401
            unauth_submit = client.post(
                f"/api/v1/mock-tests/{test_id}/submit",
                json={"responses": []},
            )
            assert unauth_submit.status_code == 401

            from app.api.deps import get_current_student_id
            from app.models.student_memory import StudentProfile
            test_sid = "00000000-0000-0000-0000-000000000001"
            if isolated_db_session.get(StudentProfile, test_sid) is None:
                isolated_db_session.add(StudentProfile(student_id=test_sid, display_name="Test Student"))
                isolated_db_session.flush()
            app.dependency_overrides[get_current_student_id] = lambda: uuid.UUID(test_sid)

            # Submit: Q1 correct ("B": +4), Q2 incorrect (["A"]: -1), Q3 omitted -> unanswered (0)
            submit1 = client.post(
                f"/api/v1/mock-tests/{test_id}/submit",
                json={
                    "responses": [
                        {"question_id": str(q_mcq_ok.question_id), "selected_options": ["b"]},
                        {"question_id": str(q_multi_ok.question_id), "selected_options": ["A"]},
                    ]
                },
            )
            assert submit1.status_code == 200
            r1 = submit1.json()
            assert r1["already_submitted"] is False
            assert r1["total_questions"] == 3
            assert r1["attempted_count"] == 2
            assert r1["correct_count"] == 1
            assert r1["incorrect_count"] == 1
            assert r1["unanswered_count"] == 1
            assert r1["score"] == 3.0  # +4 - 1 + 0
            assert r1["max_score"] == 12.0
            assert r1["accuracy_percent"] == 50.0

            fb_by_id = {f["question_id"]: f for f in r1["question_feedback"]}
            assert fb_by_id[str(q_mcq_ok.question_id)]["correct_answer"] == "B"
            assert "Snell's law" in fb_by_id[str(q_mcq_ok.question_id)]["explanation_markdown"]
            assert fb_by_id[str(q_multi_ok.question_id)]["correct_answer"] == "A, C"
            assert fb_by_id[str(q_num_ok.question_id)]["status"] == "unanswered"

            # Repeat submission with different answers MUST return frozen original result idempotently
            submit2 = client.post(
                f"/api/v1/mock-tests/{test_id}/submit",
                json={
                    "responses": [
                        {"question_id": str(q_num_ok.question_id), "numerical_answer": "9.95"},
                    ]
                },
            )
            assert submit2.status_code == 200
            r2 = submit2.json()
            assert r2["already_submitted"] is True
            assert r2["score"] == 3.0
            assert r2["unanswered_count"] == 1

            # GET /results returns exact saved feedback
            get_res = client.get(f"/api/v1/mock-tests/{test_id}/results")
            assert get_res.status_code == 200
            assert get_res.json()["score"] == 3.0

            # Also verify numerical range tolerance on a fresh test containing Q3
            gen_num = client.post(
                "/api/v1/mock-tests/generate",
                json={"subject": iso_subject, "chapter": iso_chap, "question_count": 3},
            ).json()
            sub_num = client.post(
                f"/api/v1/mock-tests/{gen_num['test_id']}/submit",
                json={
                    "responses": [
                        {"question_id": str(q_mcq_ok.question_id), "selected_options": ["B"]},
                        {"question_id": str(q_multi_ok.question_id), "selected_options": ["A", "C"]},
                        {"question_id": str(q_num_ok.question_id), "numerical_answer": 9.95},
                    ]
                },
            ).json()
            assert sub_num["correct_count"] == 3
            assert sub_num["score"] == 12.0

            # Verify 404 on unknown test_id and 422 on non-finite numerical submission
            assert client.get(f"/api/v1/mock-tests/{uuid.uuid4()}").status_code == 404
            bad_sub = client.post(
                f"/api/v1/mock-tests/{gen_num['test_id']}/submit",
                json={"responses": [{"question_id": str(q_num_ok.question_id), "numerical_answer": "NaN"}]},
            )
            assert bad_sub.status_code == 422
    finally:
        app.dependency_overrides.clear()
