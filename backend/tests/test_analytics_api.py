"""API tests for `/api/v1/analytics` endpoints using isolated transaction/mock data."""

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


class _EmptyScalarResult:
    def scalar_one(self) -> int:
        return 0

    def all(self) -> list:
        return []


class _EmptySession:
    """Minimal read-only SQLAlchemy Session stub representing a completely empty database."""

    def execute(self, _stmt) -> _EmptyScalarResult:
        return _EmptyScalarResult()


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


def _seed_isolated_paper(
    db: Session,
    *,
    exam_code: str,
    exam_name: str,
    year: int,
    subject_name: str,
    subject_code: str,
    chapter_name: str,
    concept_name: str,
    question_count: int = 1,
    positive_marks: Decimal = Decimal("4.00"),
) -> None:
    """Insert synthetic exam, paper, section, chapter, concept, and questions in current tx."""
    from sqlalchemy import select

    cat = db.execute(select(ExamCategory)).scalars().first()
    if cat is None:
        cat = ExamCategory(code=f"cat-{uuid.uuid4().hex[:6]}", display_name="Test Category")
        db.add(cat)
        db.flush()

    exam = db.execute(select(Exam).where(Exam.code == exam_code)).scalar_one_or_none()
    if exam is None:
        exam = Exam(category_id=cat.category_id, code=exam_code, name=exam_name, conducting_body="NTA")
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

    mc = db.execute(
        select(MicroConcept).where(
            MicroConcept.chapter_id == chap.chapter_id, MicroConcept.name == concept_name
        )
    ).scalar_one_or_none()
    if mc is None:
        mc = MicroConcept(chapter_id=chap.chapter_id, name=concept_name)
        db.add(mc)
        db.flush()

    src = StorageSource(
        source_name=f"src-{uuid.uuid4().hex[:6]}",
        source_type="pdf",
        original_filename=f"paper_{year}.pdf",
    )
    db.add(src)
    db.flush()

    sha = uuid.uuid4().hex * 2
    sf = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key=f"raw/test/{exam_code}/{year}/{uuid.uuid4().hex}.pdf",
        storage_layer="raw",
        original_filename=f"paper_{year}_{subject_code}.pdf",
        sha256_checksum=sha,
    )
    db.add(sf)
    db.flush()

    es = ExamSession(exam_id=exam.exam_id, exam_year=year, exam_stage="paper-1", shift_name="shift-1")
    db.add(es)
    db.flush()

    ep = ExamPaper(
        session_id=es.session_id,
        title=f"{exam_name} {year} {subject_name}",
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
        positive_marks=positive_marks,
        negative_marks=Decimal("1.00"),
    )
    db.add(sec)
    db.flush()

    for i in range(1, question_count + 1):
        q = Question(
            subject_id=subj.subject_id,
            chapter_id=chap.chapter_id,
            question_type="mcq_single",
            stem_markdown=f"Isolated synthetic {year} {chapter_name} question #{i}.",
            has_latex=False,
            content_hash=uuid.uuid4().hex * 2,
            raw_file_id=sf.file_id,
            validation_status="verified",
        )
        db.add(q)
        db.flush()

        db.add(
            QuestionMicroConcept(
                question_id=q.question_id,
                micro_concept_id=mc.micro_concept_id,
                is_primary=True,
            )
        )
        db.add(
            PaperQuestion(
                paper_id=ep.paper_id,
                section_id=sec.section_id,
                question_id=q.question_id,
                question_number=str(i),
                display_order=i,
            )
        )
    db.flush()


def test_analytics_endpoints_handle_empty_database_gracefully() -> None:
    """All 5 analytics endpoints return structured 200 JSON without fabricating data when DB is empty."""
    app.dependency_overrides[get_db] = lambda: _EmptySession()
    try:
        with TestClient(app) as client:
            ov = client.get("/api/v1/analytics/overview")
            assert ov.status_code == 200
            ov_data = ov.json()
            assert ov_data["status"] == "empty"
            assert ov_data["total_questions"] == 0
            assert ov_data["total_subjects"] == 0
            assert ov_data["total_chapters"] == 0
            assert ov_data["total_micro_concepts"] == 0
            assert ov_data["trends_available"] is False

            sub = client.get("/api/v1/analytics/subjects")
            assert sub.status_code == 200
            assert sub.json()["subjects"] == []
            assert sub.json()["total_questions"] == 0

            ch = client.get("/api/v1/analytics/chapters?subject=Physics")
            assert ch.status_code == 200
            assert ch.json()["chapters"] == []
            assert ch.json()["status"] == "empty"

            mc = client.get("/api/v1/analytics/concepts?chapter=Optics")
            assert mc.status_code == 200
            assert mc.json()["concepts"] == []
            assert mc.json()["status"] == "empty"

            tr = client.get("/api/v1/analytics/trends")
            assert tr.status_code == 200
            assert tr.json()["available"] is False
            assert tr.json()["trends"] is None
    finally:
        app.dependency_overrides.clear()


def test_analytics_api_isolated_multi_year_drilldown_and_single_year_trends(
    isolated_db_session: Session,
) -> None:
    """Verify overview, subject/chapter/concept drilldown, and single- vs multi-year trends."""
    iso_exam_single = f"iso-single-{uuid.uuid4().hex[:6]}"
    iso_exam_multi = f"iso-multi-{uuid.uuid4().hex[:6]}"
    iso_chap_chem = f"Iso Thermodynamics {uuid.uuid4().hex[:4]}"
    iso_chap_math = f"Iso Matrices {uuid.uuid4().hex[:4]}"
    iso_mc_chem = f"Iso Gibbs Free Energy {uuid.uuid4().hex[:4]}"
    iso_mc_math = f"Iso Eigenvalues {uuid.uuid4().hex[:4]}"

    app.dependency_overrides[get_db] = lambda: isolated_db_session
    try:
        with TestClient(app) as client:
            before_ov = client.get("/api/v1/analytics/overview").json()

            # 1. Seed single-year (2024) isolated exam with Chemistry (2q) + Mathematics (1q)
            _seed_isolated_paper(
                isolated_db_session,
                exam_code=iso_exam_single,
                exam_name="Isolated Single Year",
                year=2024,
                subject_name="Chemistry",
                subject_code="chemistry",
                chapter_name=iso_chap_chem,
                concept_name=iso_mc_chem,
                question_count=2,
            )
            _seed_isolated_paper(
                isolated_db_session,
                exam_code=iso_exam_single,
                exam_name="Isolated Single Year",
                year=2024,
                subject_name="Mathematics",
                subject_code="mathematics",
                chapter_name=iso_chap_math,
                concept_name=iso_mc_math,
                question_count=1,
            )

            # Overview deltas + scoped exam check (independent of live Supabase row counts)
            after_ov = client.get("/api/v1/analytics/overview").json()
            assert after_ov["total_questions"] == before_ov["total_questions"] + 3
            assert after_ov["total_papers"] == before_ov["total_papers"] + 2

            scoped_ov = client.get(f"/api/v1/analytics/overview?exam_code={iso_exam_single}").json()
            assert scoped_ov["status"] == "partial_single_year"
            assert scoped_ov["total_papers"] == 2
            assert scoped_ov["total_questions"] == 3
            assert scoped_ov["total_subjects"] == 2
            assert scoped_ov["total_chapters"] == 2
            assert scoped_ov["total_micro_concepts"] == 2
            assert scoped_ov["trends_available"] is False

            # Subject distribution check
            subj_res = client.get(f"/api/v1/analytics/subjects?exam_code={iso_exam_single}").json()
            by_subj = {s["subject"]: s for s in subj_res["subjects"]}
            assert by_subj["Chemistry"]["questions"] == 2
            assert by_subj["Mathematics"]["questions"] == 1

            # Chapter drilldown filtered by subject & exam_code
            ch_res = client.get(
                f"/api/v1/analytics/chapters?subject=Chemistry&exam_code={iso_exam_single}"
            ).json()
            assert ch_res["total_questions"] == 2
            assert len(ch_res["chapters"]) == 1
            assert ch_res["chapters"][0]["chapter"] == iso_chap_chem
            assert ch_res["chapters"][0]["micro_concepts_count"] == 1

            # Concept exploration filtered by chapter & exam_code
            mc_res = client.get(
                f"/api/v1/analytics/concepts?chapter={iso_chap_chem}&exam_code={iso_exam_single}"
            ).json()
            assert mc_res["total_questions"] == 2
            assert mc_res["total_concepts"] == 1
            assert mc_res["concepts"][0]["micro_concept"] == iso_mc_chem
            assert mc_res["concepts"][0]["questions"] == 2

            # Empty filter returns clean 200 empty state
            empty_ch = client.get("/api/v1/analytics/chapters?subject=DoesNotExist").json()
            assert empty_ch["status"] == "empty"
            assert empty_ch["chapters"] == []

            # Single-year trends must NOT fabricate multi-year trends
            single_tr = client.get(f"/api/v1/analytics/trends?exam_code={iso_exam_single}").json()
            assert single_tr["available"] is False
            assert single_tr["distinct_years_found"] == [2024]
            assert single_tr["trends"] is None

            # 2. Seed a two-year isolated exam (2024 + 2025) to verify real multi-year trends activation
            _seed_isolated_paper(
                isolated_db_session,
                exam_code=iso_exam_multi,
                exam_name="Isolated Multi Year",
                year=2024,
                subject_name="Chemistry",
                subject_code="chemistry",
                chapter_name=iso_chap_chem,
                concept_name=iso_mc_chem,
                question_count=2,
            )
            _seed_isolated_paper(
                isolated_db_session,
                exam_code=iso_exam_multi,
                exam_name="Isolated Multi Year",
                year=2025,
                subject_name="Chemistry",
                subject_code="chemistry",
                chapter_name=iso_chap_chem,
                concept_name=iso_mc_chem,
                question_count=3,
            )

            multi_tr = client.get(f"/api/v1/analytics/trends?exam_code={iso_exam_multi}").json()
            assert multi_tr["status"] == "success"
            assert multi_tr["available"] is True
            assert multi_tr["distinct_years_found"] == [2024, 2025]
            assert multi_tr["trends"] is not None
            assert multi_tr["trends"]["years"] == [2024, 2025]
            assert len(multi_tr["archetype_distribution"]) >= 1
            assert multi_tr["high_yield_intelligence"] is not None
            assert multi_tr["data_quality_safeguards"] is not None
            assert multi_tr["data_quality_safeguards"]["is_critic_verified_only"] is True

            # Dedicated Archetypes and High-Yield endpoints
            arch_res = client.get(f"/api/v1/analytics/trends/archetypes?exam_code={iso_exam_multi}").json()
            assert arch_res["status"] == "success"
            assert len(arch_res["archetype_distribution"]) >= 1

            hy_res = client.get(f"/api/v1/analytics/trends/high-yield?exam_code={iso_exam_multi}").json()
            assert hy_res["status"] == "success"
            assert hy_res["high_yield_intelligence"]["is_prediction"] is False
            assert len(hy_res["high_yield_intelligence"]["ranked_topics"]) >= 1
    finally:
        app.dependency_overrides.clear()


def test_analytics_cors_allows_local_vite_origin() -> None:
    """Verify CORS headers permit requests from the local Vite frontend origin."""
    app.dependency_overrides[get_db] = lambda: _EmptySession()
    try:
        with TestClient(app) as client:
            resp = client.get(
                "/api/v1/analytics/overview",
                headers={"Origin": "http://127.0.0.1:5173"},
            )
            assert resp.status_code == 200
            assert resp.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    finally:
        app.dependency_overrides.clear()

