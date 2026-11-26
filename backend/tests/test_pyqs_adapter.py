"""Phase 1 tests for SEPPTopyqsAdapter (read-only Supabase -> pyqs dataclass reconstruction)."""

from collections.abc import Generator
from decimal import Decimal
import uuid

from pyqs import analysis as pyqs_analysis
import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.session import get_engine
from app.models import (
    EXAM_DATA_SCHEMA,
    STORAGE_SCHEMA,
    AnswerKey,
    AnswerKeyEntry,
    Chapter,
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
    Subject,
)
from app.services.pyqs_adapter import (
    SEPP_TO_PYQS_TYPE_MAP,
    SEPPTopyqsAdapter,
    UNCLASSIFIED_TOPIC,
    normalize_question_type,
)


@pytest.fixture()
def pg_adapter_session() -> Generator[Session, None, None]:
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


def _seed_two_papers(session: Session) -> tuple[uuid.UUID, uuid.UUID]:
    """Seed two papers across different years and exams with rich question types."""
    cat = ExamCategory(code="test_entrance", display_name="Test Entrance Exams")
    session.add(cat)
    session.flush()

    exam1 = Exam(
        category_id=cat.category_id,
        code="jee-main-test",
        name="JEE Main Test",
        conducting_body="NTA",
        default_language="en",
    )
    exam2 = Exam(
        category_id=cat.category_id,
        code="cbse-12-test",
        name="CBSE Class 12 Test",
        conducting_body="CBSE",
        default_language="en",
    )
    session.add_all([exam1, exam2])
    session.flush()

    sess_2023 = ExamSession(exam_id=exam1.exam_id, exam_year=2023, exam_stage="session-1")
    sess_2024 = ExamSession(exam_id=exam2.exam_id, exam_year=2024, exam_stage="board-exam")
    session.add_all([sess_2023, sess_2024])
    session.flush()

    src = StorageSource(source_name="Test Source", source_type="pdf", original_filename="test.pdf")
    session.add(src)
    session.flush()

    sf1 = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key="raw/test/jee_2023.pdf",
        storage_layer="raw",
        original_filename="jee_2023.pdf",
        sha256_checksum="1" * 64,
    )
    sf2 = StoredFile(
        primary_source_id=src.source_id,
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key="raw/test/cbse_2024.pdf",
        storage_layer="raw",
        original_filename="cbse_2024.pdf",
        sha256_checksum="2" * 64,
    )
    session.add_all([sf1, sf2])
    session.flush()

    paper1 = ExamPaper(
        session_id=sess_2023.session_id,
        paper_code="S1",
        title="JEE Main 2023 Physics",
        primary_language="en",
        raw_file_id=sf1.file_id,
    )
    paper2 = ExamPaper(
        session_id=sess_2024.session_id,
        paper_code="55/1/1",
        title="CBSE 2024 Physics",
        primary_language="en",
        raw_file_id=sf2.file_id,
    )
    session.add_all([paper1, paper2])
    session.flush()

    subj = Subject(code="physics-test", name="Physics")
    session.add(subj)
    session.flush()

    ch_elec = Chapter(subject_id=subj.subject_id, name="Electrostatics")
    session.add(ch_elec)
    session.flush()

    mc_gauss = MicroConcept(chapter_id=ch_elec.chapter_id, name="Gauss Law")
    mc_flux = MicroConcept(chapter_id=ch_elec.chapter_id, name="Electric Flux")
    session.add_all([mc_gauss, mc_flux])
    session.flush()

    sec1 = PaperSection(
        paper_id=paper1.paper_id,
        section_name="Section A",
        section_order=1,
        subject_id=subj.subject_id,
        positive_marks=Decimal("4.00"),
        negative_marks=Decimal("1.00"),
    )
    session.add(sec1)
    session.flush()

    # Question 1 (display_order=2 to test ordering!) — Assertion-Reason with chapter & concepts
    q_ar = Question(
        subject_id=subj.subject_id,
        chapter_id=ch_elec.chapter_id,
        question_type="assertion_reason",
        stem_markdown="Evaluate Assertion and Reason.",
        has_latex=True,
        format_data={
            "assertion": "Electric flux through a closed surface depends only on enclosed charge.",
            "reason": "Gauss law states $\\Phi = q / \\varepsilon_0$.",
        },
        answer_payload={"is_dropped": False, "correct_option_labels": ["A"]},
        difficulty="hard",
        blooms_level="analyze",
        content_hash="a" * 64,
        raw_file_id=sf1.file_id,
        source_page_number=3,
        validation_status="verified",
    )
    # Question 2 (display_order=1, should appear FIRST!) — MCQ without chapter & without answer key
    q_no_chap = Question(
        subject_id=subj.subject_id,
        chapter_id=None,
        question_type="mcq_single",
        stem_markdown="Unclassified chapter question without answer key.",
        has_latex=False,
        format_data={},
        answer_payload={"is_dropped": False},
        difficulty="easy",
        blooms_level="remember",
        content_hash="b" * 64,
        raw_file_id=sf1.file_id,
        source_page_number=1,
        validation_status="unverified",
    )
    # Question 3 on paper 2 — Descriptive with sub_questions (Parts)
    q_parts = Question(
        subject_id=subj.subject_id,
        chapter_id=ch_elec.chapter_id,
        question_type="descriptive_short",
        stem_markdown="Answer the following parts:",
        has_latex=False,
        format_data={
            "sub_questions": [
                {"part_label": "a", "stem": "State Gauss law.", "marks": 1},
                {"part_label": "b", "stem": "Apply it to a spherical shell.", "marks": 2},
            ]
        },
        answer_payload={"is_dropped": False},
        difficulty="medium",
        blooms_level="apply",
        content_hash="c" * 64,
        raw_file_id=sf2.file_id,
        source_page_number=5,
        validation_status="human_reviewed",
    )
    session.add_all([q_ar, q_no_chap, q_parts])
    session.flush()

    # Attach options out of order to verify option display_order sorting
    session.add_all(
        [
            QuestionOption(
                question_id=q_ar.question_id,
                option_label="B",
                option_text="Both true but R not explanation",
                is_correct=False,
                display_order=2,
            ),
            QuestionOption(
                question_id=q_ar.question_id,
                option_label="A",
                option_text="Both true and R explains A",
                is_correct=True,
                display_order=1,
            ),
            QuestionOption(
                question_id=q_no_chap.question_id,
                option_label="A",
                option_text="Opt 1",
                is_correct=False,
                display_order=1,
            ),
            QuestionOption(
                question_id=q_no_chap.question_id,
                option_label="B",
                option_text="Opt 2",
                is_correct=False,
                display_order=2,
            ),
        ]
    )

    session.add_all(
        [
            QuestionMicroConcept(
                question_id=q_ar.question_id,
                micro_concept_id=mc_gauss.micro_concept_id,
                is_primary=True,
            ),
            QuestionMicroConcept(
                question_id=q_ar.question_id,
                micro_concept_id=mc_flux.micro_concept_id,
                is_primary=False,
            ),
            QuestionExplanation(
                question_id=q_ar.question_id,
                solution_markdown="By Gauss theorem $\\Phi = q_{in}/\\varepsilon_0$.",
                provenance="subject_expert",
                is_primary=True,
            ),
        ]
    )

    # PaperQuestion placements: q_no_chap is display_order=1 ("1"), q_ar is display_order=2 ("2")
    session.add_all(
        [
            PaperQuestion(
                paper_id=paper1.paper_id,
                section_id=sec1.section_id,
                question_id=q_ar.question_id,
                question_number="2",
                display_order=2,
                positive_marks_override=Decimal("4.00"),
                negative_marks_override=Decimal("1.00"),
            ),
            PaperQuestion(
                paper_id=paper1.paper_id,
                section_id=sec1.section_id,
                question_id=q_no_chap.question_id,
                question_number="1",
                display_order=1,
            ),
            PaperQuestion(
                paper_id=paper2.paper_id,
                section_id=None,
                question_id=q_parts.question_id,
                question_number="10",
                display_order=1,
            ),
        ]
    )

    ak = AnswerKey(
        paper_id=paper1.paper_id,
        key_type="official_final",
        is_canonical=True,
        source_file_id=sf1.file_id,
    )
    session.add(ak)
    session.flush()
    session.add(
        AnswerKeyEntry(
            answer_key_id=ak.answer_key_id,
            question_id=q_ar.question_id,
            is_dropped=False,
            correct_option_labels=["A"],
        )
    )
    session.flush()
    return paper1.paper_id, paper2.paper_id


def test_reconstruct_paper_ordering_options_metadata_and_pyqs_compatibility(
    pg_adapter_session: Session,
) -> None:
    p1_id, _ = _seed_two_papers(pg_adapter_session)
    adapter = SEPPTopyqsAdapter()
    papers = adapter.load_papers(pg_adapter_session, paper_ids=[p1_id])

    assert len(papers) == 1
    paper = papers[0]
    assert paper.exam == "JEE Main Test"
    assert paper.year == 2023
    assert paper.subject == "Physics"
    assert paper.board == "NTA"
    assert paper.path == "raw/test/jee_2023.pdf"
    assert paper.latex is True
    assert paper.total_questions == 2
    assert paper.total_marks == 8.0

    # Verify question ordering (display_order 1 -> Q1, display_order 2 -> Q2)
    q1, q2 = paper.questions
    assert q1.id == "Q1"
    assert q2.id == "Q2"

    # Verify Paper.add() runtime metadata
    assert q1.source == "raw/test/jee_2023.pdf"
    assert q1.year == 2023
    assert q1.paper_id == id(paper)

    # Verify missing chapter -> "Unclassified" (never silently uses subject name!) and missing answer -> None
    assert q1.topic == UNCLASSIFIED_TOPIC
    assert q1.answer is None

    # Verify chapter, micro-concepts, option ordering, assertion/reason, and extra metadata on Q2
    assert q2.topic == "Electrostatics"
    assert q2.concepts == ["Gauss Law", "Electric Flux"]
    assert [o.label for o in q2.options] == ["A", "B"]
    assert q2.answer == "A"
    assert q2.assertion is not None and "Electric flux" in q2.assertion
    assert q2.reason is not None and "Gauss law" in q2.reason
    assert q2.extra["difficulty"] == "hard"
    assert q2.extra["blooms_level"] == "analyze"
    assert q2.extra["negative_marks"] == "1"
    assert q2.extra["source_page"] == "3"
    assert q2.extra["source_sha256"] == "1" * 64
    assert "Gauss theorem" in q2.extra["explanation"]

    # Verify native pyqs analysis functions work directly on reconstructed Paper
    summary = pyqs_analysis.summarise([paper])
    assert summary.questions == 2
    assert summary.marks == 8.0


def test_subparts_and_question_type_normalization(pg_adapter_session: Session) -> None:
    for sepp_t, expected_pyqs_t in SEPP_TO_PYQS_TYPE_MAP.items():
        assert normalize_question_type(sepp_t) == expected_pyqs_t

    _, p2_id = _seed_two_papers(pg_adapter_session)
    papers = SEPPTopyqsAdapter().load_papers(pg_adapter_session, paper_ids=[p2_id])
    assert len(papers) == 1
    q = papers[0].questions[0]
    assert q.type == "short_answer"
    assert len(q.parts) == 2
    assert q.parts[0].id == "a"
    assert q.parts[0].marks == 1.0
    assert q.effective_marks == 3.0  # Inferred from parts (1 + 2)


def test_filtering_by_exam_year_and_paper_id(pg_adapter_session: Session) -> None:
    p1_id, p2_id = _seed_two_papers(pg_adapter_session)
    adapter = SEPPTopyqsAdapter()

    by_exam = adapter.load_papers(pg_adapter_session, exam_code="jee-main-test")
    assert len(by_exam) == 1 and by_exam[0].year == 2023

    by_year = adapter.load_papers(
        pg_adapter_session, years=[2024], paper_ids=[p1_id, p2_id]
    )
    assert len(by_year) == 1 and by_year[0].exam == "CBSE Class 12 Test"

    by_both_ids = adapter.load_papers(pg_adapter_session, paper_ids=[p1_id, p2_id])
    assert len(by_both_ids) == 2


def test_adapter_is_strictly_read_only(pg_adapter_session: Session) -> None:
    p1_id, _ = _seed_two_papers(pg_adapter_session)
    adapter = SEPPTopyqsAdapter()

    write_statements: list[str] = []

    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        upper = statement.lstrip().upper()
        if not upper.startswith("SELECT"):
            write_statements.append(statement)

    event.listen(pg_adapter_session.bind, "before_cursor_execute", _before_cursor_execute)
    try:
        papers = adapter.load_papers(pg_adapter_session, paper_ids=[p1_id])
        assert len(papers) == 1
        assert len(pg_adapter_session.new) == 0
        assert len(pg_adapter_session.dirty) == 0
        assert len(pg_adapter_session.deleted) == 0
        assert write_statements == []
    finally:
        event.remove(pg_adapter_session.bind, "before_cursor_execute", _before_cursor_execute)
