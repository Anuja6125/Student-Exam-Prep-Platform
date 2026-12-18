"""SQLAlchemy ORM models for the `exam_data` schema (processed-data-schema.sql)."""

from datetime import date, datetime
from decimal import Decimal
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.storage import STORAGE_SCHEMA

EXAM_DATA_SCHEMA = "exam_data"


class ExamCategory(Base):
    __tablename__ = "exam_categories"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Exam(Base):
    __tablename__ = "exams"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    exam_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.exam_categories.category_id", ondelete="RESTRICT"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    conducting_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_language: Mapped[str] = mapped_column(Text, nullable=False, default="en")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ExamSession(Base):
    __tablename__ = "exam_sessions"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    exam_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.exams.exam_id", ondelete="RESTRICT"),
        nullable=False,
    )
    exam_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    exam_stage: Mapped[str | None] = mapped_column(Text, nullable=True)
    shift_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    exam_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    set_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Subject(Base):
    __tablename__ = "subjects"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Chapter(Base):
    __tablename__ = "chapters"
    __table_args__ = (
        UniqueConstraint("subject_id", "name", name="uq_chapters_subject_name"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.subjects.subject_id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MicroConcept(Base):
    __tablename__ = "micro_concepts"
    __table_args__ = (
        UniqueConstraint("chapter_id", "name", name="uq_micro_concepts_chapter_name"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    micro_concept_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.chapters.chapter_id", ondelete="RESTRICT"),
        nullable=False,
    )
    topic_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.topics.topic_id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ExamPaper(Base):
    __tablename__ = "exam_papers"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    paper_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.exam_sessions.session_id", ondelete="RESTRICT"),
        nullable=False,
    )
    paper_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    primary_language: Mapped[str] = mapped_column(Text, nullable=False, default="en")
    total_marks: Mapped[Decimal | None] = mapped_column(Numeric(7, 2), nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PaperSection(Base):
    __tablename__ = "paper_sections"
    __table_args__ = (
        UniqueConstraint("paper_id", "section_order", name="uq_paper_sections_order"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    section_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    paper_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.exam_papers.paper_id", ondelete="CASCADE"),
        nullable=False,
    )
    section_name: Mapped[str] = mapped_column(Text, nullable=False)
    section_order: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.subjects.subject_id", ondelete="SET NULL"),
        nullable=True,
    )
    positive_marks: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("1.00")
    )
    negative_marks: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("0.00")
    )
    unattempted_marks: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("0.00")
    )
    partial_marking: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    partial_marking_rule: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_limit: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)


class SharedContext(Base):
    __tablename__ = "shared_contexts"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    context_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    context_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    language_code: Mapped[str] = mapped_column(Text, nullable=False, default="en")
    body_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    has_latex: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tables_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    source_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    context_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.shared_contexts.context_id", ondelete="SET NULL"),
        nullable=True,
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.subjects.subject_id", ondelete="RESTRICT"),
        nullable=False,
    )
    chapter_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.chapters.chapter_id", ondelete="SET NULL"),
        nullable=True,
    )
    question_type: Mapped[str] = mapped_column(String(32), nullable=False)
    language_code: Mapped[str] = mapped_column(Text, nullable=False, default="en")
    stem_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    has_latex: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    format_data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    answer_payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    blooms_level: Mapped[str] = mapped_column(String(16), nullable=False, default="understand")
    estimated_time_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"),
        nullable=False,
    )
    extracted_json_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="SET NULL"),
        nullable=True,
    )
    source_page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pipeline_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unverified"
    )
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    validation_issues: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PaperQuestion(Base):
    __tablename__ = "paper_questions"
    __table_args__ = (
        UniqueConstraint("paper_id", "question_number", name="uq_paper_questions_number"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    paper_question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    paper_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.exam_papers.paper_id", ondelete="CASCADE"),
        nullable=False,
    )
    section_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.paper_sections.section_id", ondelete="SET NULL"),
        nullable=True,
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.questions.question_id", ondelete="RESTRICT"),
        nullable=False,
    )
    question_number: Mapped[str] = mapped_column(Text, nullable=False)
    display_order: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    internal_choice_group: Mapped[str | None] = mapped_column(Text, nullable=True)
    positive_marks_override: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    negative_marks_override: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)


class QuestionOption(Base):
    __tablename__ = "question_options"
    __table_args__ = (
        UniqueConstraint("question_id", "option_label", name="uq_question_options_label"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    option_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.questions.question_id", ondelete="CASCADE"),
        nullable=False,
    )
    option_label: Mapped[str] = mapped_column(Text, nullable=False)
    option_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    asset_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"),
        nullable=True,
    )
    display_order: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class QuestionExplanation(Base):
    __tablename__ = "question_explanations"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    explanation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.questions.question_id", ondelete="CASCADE"),
        nullable=False,
    )
    solution_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    shortcut_method: Mapped[str | None] = mapped_column(Text, nullable=True)
    provenance: Mapped[str] = mapped_column(String(32), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AnswerKey(Base):
    __tablename__ = "answer_keys"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    answer_key_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    paper_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.exam_papers.paper_id", ondelete="CASCADE"),
        nullable=False,
    )
    key_type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_canonical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AnswerKeyEntry(Base):
    __tablename__ = "answer_key_entries"
    __table_args__ = (
        UniqueConstraint("answer_key_id", "question_id", name="uq_answer_key_entries_pair"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    answer_key_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.answer_keys.answer_key_id", ondelete="CASCADE"),
        nullable=False,
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.questions.question_id", ondelete="RESTRICT"),
        nullable=False,
    )
    is_dropped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    correct_option_labels: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    numerical_answer: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)


class QuestionMicroConcept(Base):
    __tablename__ = "question_micro_concepts"
    __table_args__ = {"schema": EXAM_DATA_SCHEMA}

    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.questions.question_id", ondelete="CASCADE"),
        primary_key=True,
    )
    micro_concept_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.micro_concepts.micro_concept_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Topic(Base):
    __tablename__ = "topics"
    __table_args__ = (
        UniqueConstraint("chapter_id", "name", name="uq_topics_chapter_name"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    topic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.chapters.chapter_id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    display_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ConceptRelationship(Base):
    __tablename__ = "concept_relationships"
    __table_args__ = (
        UniqueConstraint(
            "source_concept_id",
            "target_concept_id",
            "relationship_type",
            name="uq_concept_relationships_edge",
        ),
        {"schema": EXAM_DATA_SCHEMA},
    )

    relationship_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source_concept_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.micro_concepts.micro_concept_id", ondelete="CASCADE"),
        nullable=False,
    )
    target_concept_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.micro_concepts.micro_concept_id", ondelete="CASCADE"),
        nullable=False,
    )
    relationship_type: Mapped[str] = mapped_column(String(32), nullable=False)  # 'prerequisite_of', 'related_to'
    weight: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False, default=Decimal("1.00"))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_cross_chapter: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TopicRelationship(Base):
    __tablename__ = "topic_relationships"
    __table_args__ = (
        UniqueConstraint(
            "source_chapter_id",
            "target_chapter_id",
            "relationship_type",
            name="uq_topic_relationships_edge",
        ),
        {"schema": EXAM_DATA_SCHEMA},
    )

    relationship_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source_chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.chapters.chapter_id", ondelete="CASCADE"),
        nullable=False,
    )
    target_chapter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.chapters.chapter_id", ondelete="CASCADE"),
        nullable=False,
    )
    relationship_type: Mapped[str] = mapped_column(String(32), nullable=False, default="depends_on")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class QuestionAsset(Base):
    """Visual asset (diagram, figure, plot, circuit) linked to a question, option, or explanation."""

    __tablename__ = "question_assets"
    __table_args__ = (
        CheckConstraint(
            "role IN ('stem', 'option', 'explanation')",
            name="chk_question_assets_role",
        ),
        CheckConstraint(
            "extraction_method IN ('embedded_raster', 'page_crop')",
            name="chk_question_assets_extraction_method",
        ),
        CheckConstraint(
            "verification_status IN ('needs_review', 'verified', 'rejected')",
            name="chk_question_assets_verification_status",
        ),
        CheckConstraint("display_order > 0", name="chk_question_assets_display_order_pos"),
        CheckConstraint("source_page_number > 0", name="chk_question_assets_page_pos"),
        CheckConstraint(
            "(role = 'option' AND option_id IS NOT NULL) OR (role <> 'option' AND option_id IS NULL)",
            name="chk_question_assets_option_role",
        ),
        CheckConstraint(
            "bbox IS NULL OR ("
            "(bbox ? 'x0') AND (bbox ? 'y0') AND (bbox ? 'x1') AND (bbox ? 'y1') AND (bbox ? 'dpi') "
            "AND ((bbox->>'x1')::float > (bbox->>'x0')::float) "
            "AND ((bbox->>'y1')::float > (bbox->>'y0')::float) "
            "AND ((bbox->>'dpi')::float > 0)"
            ")",
            name="chk_question_assets_bbox_valid",
        ),
        Index("ix_question_assets_question_id", "question_id"),
        Index("ix_question_assets_stored_file_id", "stored_file_id"),
        Index("ix_question_assets_verification_status", "verification_status"),
        Index("ix_question_assets_question_order", "question_id", "display_order"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.questions.question_id", ondelete="CASCADE"),
        nullable=False,
    )
    stored_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    option_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{EXAM_DATA_SCHEMA}.question_options.option_id", ondelete="CASCADE"),
        nullable=True,
    )
    display_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    source_page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    bbox: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="needs_review"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    question: Mapped["Question"] = relationship("Question", backref="assets")
    option: Mapped["QuestionOption | None"] = relationship("QuestionOption", backref="assets")
    stored_file: Mapped["StoredFile"] = relationship("StoredFile", backref="question_assets")


class QuestionMathAsset(Base):
    """Structured equation image provenance and optional LaTeX for a question."""

    __tablename__ = "question_math_assets"
    __table_args__ = (
        CheckConstraint("equation_order > 0", name="chk_math_assets_order_pos"),
        CheckConstraint("source_page_number > 0", name="chk_math_assets_page_pos"),
        CheckConstraint(
            "extraction_method IN ('pymupdf_crop', 'vision_crop', 'ocr_math')",
            name="chk_math_assets_method",
        ),
        CheckConstraint(
            "latex_verification_status IN ('needs_review', 'verified', 'rejected')",
            name="chk_math_assets_latex_status",
        ),
        CheckConstraint(
            "verification_status IN ('needs_review', 'verified', 'rejected')",
            name="chk_math_assets_status",
        ),
        {"schema": EXAM_DATA_SCHEMA},
    )

    math_asset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{EXAM_DATA_SCHEMA}.questions.question_id", ondelete="CASCADE"), nullable=False
    )
    raw_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"), nullable=False
    )
    stored_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"), nullable=False
    )
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    equation_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    source_page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    bbox: Mapped[dict] = mapped_column(JSONB, nullable=False)
    latex: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False)
    latex_verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="needs_review")
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="needs_review")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DocumentProcessingRun(Base):
    """Durable document-level and stage-level extraction state for crash-safe resume."""

    __tablename__ = "document_processing_runs"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')", name="chk_doc_runs_status"),
        CheckConstraint("last_completed_page >= 0", name="chk_doc_runs_last_page"),
        {"schema": EXAM_DATA_SCHEMA},
    )

    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    raw_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{STORAGE_SCHEMA}.stored_files.file_id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    last_completed_page: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stage_status: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error_log: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
