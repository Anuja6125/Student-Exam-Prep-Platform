"""Read-only Supabase adapter reconstructing SEPP database records into `pyqs` dataclasses."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import sys
from typing import Any
import uuid

# Ensure local pyqs-main/src is importable even if not pip-installed in editable mode
_PYQS_SRC = Path(__file__).resolve().parents[3] / "pyqs-main" / "src"
if _PYQS_SRC.exists() and str(_PYQS_SRC) not in sys.path:
    sys.path.insert(0, str(_PYQS_SRC))

from pyqs.models import Option, Paper, Part, Question, clean_text  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models import (  # noqa: E402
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
    Question as QuestionModel,
    QuestionExplanation,
    QuestionMicroConcept,
    QuestionOption,
    StoredFile,
    Subject,
)

UNCLASSIFIED_TOPIC = "Unclassified"

# Deterministic mapping from SEPP question_type enum values to canonical pyqs types
SEPP_TO_PYQS_TYPE_MAP: dict[str, str] = {
    "mcq_single": "mcq",
    "mcq_multiple": "mcq_multiple",
    "numerical": "numerical",
    "assertion_reason": "assertion_reason",
    "match_following": "match",
    "multi_statement": "mcq",
    "case_study": "case_study",
    "fill_in_blank": "fill_blank",
    "descriptive_short": "short_answer",
    "descriptive_long": "long_answer",
    "essay": "long_answer",
}


def normalize_question_type(sepp_type: str | None) -> str:
    """Normalize a SEPP question_type string into a canonical pyqs question type."""
    if not sepp_type:
        return "unknown"
    key = sepp_type.strip().lower()
    return SEPP_TO_PYQS_TYPE_MAP.get(key, key)


def _format_number(value: Any) -> str:
    num = float(value)
    return str(int(num)) if num.is_integer() else f"{num:g}"


def _resolve_answer_string(
    question: QuestionModel,
    options: list[QuestionOption],
    ak_entry: AnswerKeyEntry | None,
) -> str | None:
    """Determine the canonical answer string without inventing missing values."""
    if ak_entry is not None:
        if ak_entry.is_dropped:
            return None
        if ak_entry.correct_option_labels:
            return ",".join(str(lbl).strip().upper() for lbl in ak_entry.correct_option_labels if str(lbl).strip())
        if isinstance(ak_entry.numerical_answer, dict):
            exact = ak_entry.numerical_answer.get("exact_value")
            if exact is not None:
                return _format_number(exact)

    correct_opts = [opt.option_label.strip().upper() for opt in options if opt.is_correct and opt.option_label.strip()]
    if correct_opts:
        return ",".join(correct_opts)

    payload = question.answer_payload or {}
    if isinstance(payload, dict) and not payload.get("is_dropped"):
        labels = payload.get("correct_option_labels")
        if isinstance(labels, list) and labels:
            return ",".join(str(lbl).strip().upper() for lbl in labels if str(lbl).strip())

        numerical = payload.get("numerical")
        if isinstance(numerical, dict):
            if numerical.get("exact_value") is not None:
                return _format_number(numerical["exact_value"])
            if numerical.get("min_value") is not None and numerical.get("max_value") is not None:
                return f"{_format_number(numerical['min_value'])}..{_format_number(numerical['max_value'])}"

        blanks = payload.get("fill_in_blank_values")
        if isinstance(blanks, list) and blanks:
            return ", ".join(str(b).strip() for b in blanks if str(b).strip())

        descriptive = payload.get("descriptive")
        if isinstance(descriptive, dict) and descriptive.get("model_answer"):
            return clean_text(str(descriptive["model_answer"]))

    return None


def _extract_parts(format_data: dict[str, Any]) -> list[Part]:
    """Reconstruct pyqs Part objects from SEPP format_data.sub_questions."""
    raw_parts = format_data.get("sub_questions")
    if not isinstance(raw_parts, list):
        return []

    parts: list[Part] = []
    for idx, item in enumerate(raw_parts, start=1):
        if not isinstance(item, dict):
            continue
        part_id = str(item.get("part_label") or idx).strip()
        part_text = clean_text(str(item.get("stem") or ""))
        raw_marks = item.get("marks")
        part_marks = float(raw_marks) if raw_marks is not None else None
        parts.append(Part(id=part_id, text=part_text, marks=part_marks))
    return parts


class SEPPTopyqsAdapter:
    """Read-only adapter reconstructing Supabase `exam_data` records into `pyqs.models.Paper`."""

    def load_papers(
        self,
        session: Session,
        exam_code: str | None = None,
        years: Sequence[int] | None = None,
        paper_ids: Sequence[uuid.UUID | str] | None = None,
        only_verified: bool = False,
    ) -> list[Paper]:
        """Load and reconstruct `pyqs.models.Paper` instances using read-only SELECT queries."""
        stmt = (
            select(ExamPaper, ExamSession, Exam, ExamCategory, StoredFile)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
            .join(ExamCategory, ExamCategory.category_id == Exam.category_id)
            .join(StoredFile, StoredFile.file_id == ExamPaper.raw_file_id)
            .order_by(ExamSession.exam_year.asc(), Exam.code.asc(), ExamPaper.created_at.asc())
        )

        if exam_code is not None and exam_code.strip():
            stmt = stmt.where(Exam.code == exam_code.strip().lower())

        if years is not None:
            year_list = [int(y) for y in years]
            if not year_list:
                return []
            stmt = stmt.where(ExamSession.exam_year.in_(year_list))

        if paper_ids is not None:
            uuid_list = [
                pid if isinstance(pid, uuid.UUID) else uuid.UUID(str(pid))
                for pid in paper_ids
            ]
            if not uuid_list:
                return []
            stmt = stmt.where(ExamPaper.paper_id.in_(uuid_list))

        paper_tuples = session.execute(stmt).all()
        if not paper_tuples:
            return []

        papers: list[Paper] = []
        for exam_paper, exam_session, exam, exam_category, stored_file in paper_tuples:
            paper_obj = self._reconstruct_single_paper(
                session=session,
                exam_paper=exam_paper,
                exam_session=exam_session,
                exam=exam,
                exam_category=exam_category,
                stored_file=stored_file,
                only_verified=only_verified,
            )
            if paper_obj is not None and len(paper_obj.questions) > 0:
                papers.append(paper_obj)

        return papers

    def count_questions_by_status(
        self,
        session: Session,
        exam_code: str | None = None,
        years: Sequence[int] | None = None,
    ) -> dict[str, int]:
        """Count questions grouped by validation_status in the requested scope."""
        from sqlalchemy import func

        stmt = (
            select(QuestionModel.validation_status, func.count(QuestionModel.question_id))
            .join(PaperQuestion, PaperQuestion.question_id == QuestionModel.question_id)
            .join(ExamPaper, ExamPaper.paper_id == PaperQuestion.paper_id)
            .join(ExamSession, ExamSession.session_id == ExamPaper.session_id)
            .join(Exam, Exam.exam_id == ExamSession.exam_id)
            .group_by(QuestionModel.validation_status)
        )
        if exam_code and exam_code.strip():
            stmt = stmt.where(Exam.code == exam_code.strip().lower())
        if years is not None:
            stmt = stmt.where(ExamSession.exam_year.in_([int(y) for y in years]))

        counts: dict[str, int] = {}
        for status, cnt in session.execute(stmt).all():
            st_key = str(status) if status is not None else "unverified"
            counts[st_key] = int(cnt or 0)
        return counts

    def _reconstruct_single_paper(
        self,
        session: Session,
        exam_paper: ExamPaper,
        exam_session: ExamSession,
        exam: Exam,
        exam_category: ExamCategory,
        stored_file: StoredFile,
        only_verified: bool = False,
    ) -> Paper | None:
        # Query ordered paper questions with their sections, subjects, and optional chapters
        pq_stmt = (
            select(PaperQuestion, QuestionModel, PaperSection, Subject, Chapter)
            .join(QuestionModel, QuestionModel.question_id == PaperQuestion.question_id)
            .outerjoin(PaperSection, PaperSection.section_id == PaperQuestion.section_id)
            .join(Subject, Subject.subject_id == QuestionModel.subject_id)
            .outerjoin(Chapter, Chapter.chapter_id == QuestionModel.chapter_id)
            .where(PaperQuestion.paper_id == exam_paper.paper_id)
            .order_by(PaperQuestion.display_order.asc(), PaperQuestion.question_number.asc())
        )
        if only_verified:
            pq_stmt = pq_stmt.where(QuestionModel.validation_status == "verified")
        pq_rows = session.execute(pq_stmt).all()

        question_ids = [q.question_id for _, q, _, _, _ in pq_rows]

        # Batch-load options, micro-concepts, explanations, and canonical answer key entries
        options_by_qid: dict[uuid.UUID, list[QuestionOption]] = {qid: [] for qid in question_ids}
        concepts_by_qid: dict[uuid.UUID, list[str]] = {qid: [] for qid in question_ids}
        explanation_by_qid: dict[uuid.UUID, QuestionExplanation] = {}
        ak_entry_by_qid: dict[uuid.UUID, AnswerKeyEntry] = {}

        if question_ids:
            opt_rows = (
                session.execute(
                    select(QuestionOption)
                    .where(QuestionOption.question_id.in_(question_ids))
                    .order_by(QuestionOption.display_order.asc(), QuestionOption.option_label.asc())
                )
                .scalars()
                .all()
            )
            for opt in opt_rows:
                options_by_qid.setdefault(opt.question_id, []).append(opt)

            mc_rows = session.execute(
                select(QuestionMicroConcept.question_id, MicroConcept.name)
                .join(MicroConcept, MicroConcept.micro_concept_id == QuestionMicroConcept.micro_concept_id)
                .where(QuestionMicroConcept.question_id.in_(question_ids))
                .order_by(QuestionMicroConcept.is_primary.desc(), MicroConcept.name.asc())
            ).all()
            for qid, mc_name in mc_rows:
                if mc_name and mc_name.strip() and mc_name.strip().lower() != "unclassified":
                    concepts_by_qid.setdefault(qid, []).append(mc_name.strip())

            exp_rows = (
                session.execute(
                    select(QuestionExplanation)
                    .where(QuestionExplanation.question_id.in_(question_ids))
                    .order_by(QuestionExplanation.is_primary.desc(), QuestionExplanation.created_at.asc())
                )
                .scalars()
                .all()
            )
            for exp in exp_rows:
                explanation_by_qid.setdefault(exp.question_id, exp)

            ak_rows = session.execute(
                select(AnswerKeyEntry, AnswerKey.is_canonical)
                .join(AnswerKey, AnswerKey.answer_key_id == AnswerKeyEntry.answer_key_id)
                .where(
                    AnswerKey.paper_id == exam_paper.paper_id,
                    AnswerKeyEntry.question_id.in_(question_ids),
                )
                .order_by(AnswerKey.is_canonical.desc(), AnswerKey.created_at.desc())
            ).all()
            for ak_entry, _ in ak_rows:
                ak_entry_by_qid.setdefault(ak_entry.question_id, ak_entry)

        # Resolve paper-level subject from first question or section
        paper_subject: str | None = None
        for _, _, _, subj, _ in pq_rows:
            if subj and subj.name:
                paper_subject = subj.name
                break

        paper_warnings: list[str] = []
        any_latex = False
        for pq, q_model, _, _, _ in pq_rows:
            if q_model.has_latex:
                any_latex = True
            for issue in q_model.validation_issues or []:
                if isinstance(issue, str) and issue.strip():
                    paper_warnings.append(f"Q{pq.question_number}: {issue.strip()}")

        paper = Paper(
            path=stored_file.s3_key or stored_file.original_filename,
            exam=exam.name or exam.code,
            year=int(exam_session.exam_year),
            subject=paper_subject,
            board=exam.conducting_body or exam_category.display_name,
            title=exam_paper.title,
            latex=any_latex,
            schema_version="1.0.0",
            warnings=paper_warnings,
        )

        for pq, q_model, section, subj, chapter in pq_rows:
            raw_qno = pq.question_number.strip()
            pyqs_qid = raw_qno if raw_qno.upper().startswith("Q") else f"Q{raw_qno}"

            # Marks resolution: per-question override -> section default -> None
            if pq.positive_marks_override is not None:
                q_marks: float | None = float(pq.positive_marks_override)
            elif section is not None and section.positive_marks is not None:
                q_marks = float(section.positive_marks)
            else:
                q_marks = None

            if pq.negative_marks_override is not None:
                neg_marks: float = float(pq.negative_marks_override)
            elif section is not None and section.negative_marks is not None:
                neg_marks = float(section.negative_marks)
            else:
                neg_marks = 0.0

            # Strictly map chapter name to topic; use "Unclassified" when chapter is unavailable
            topic_name = (
                chapter.name.strip()
                if (chapter is not None and chapter.name and chapter.name.strip())
                else UNCLASSIFIED_TOPIC
            )

            q_opts = options_by_qid.get(q_model.question_id, [])
            pyqs_options = [
                Option(label=o.option_label.strip(), text=clean_text(o.option_text))
                for o in q_opts
            ]

            format_data = q_model.format_data if isinstance(q_model.format_data, dict) else {}
            raw_assertion = format_data.get("assertion")
            raw_reason = format_data.get("reason")
            assertion_str = clean_text(str(raw_assertion)) if raw_assertion else None
            reason_str = clean_text(str(raw_reason)) if raw_reason else None
            parts = _extract_parts(format_data)

            answer_str = _resolve_answer_string(
                question=q_model,
                options=q_opts,
                ak_entry=ak_entry_by_qid.get(q_model.question_id),
            )

            extra: dict[str, str] = {
                "question_uuid": str(q_model.question_id),
                "paper_uuid": str(exam_paper.paper_id),
                "sepp_question_type": q_model.question_type,
                "subject": subj.name,
                "difficulty": q_model.difficulty,
                "blooms_level": q_model.blooms_level,
                "validation_status": q_model.validation_status,
                "negative_marks": _format_number(neg_marks),
            }
            if q_model.format_data and isinstance(q_model.format_data, dict):
                extra["format_data"] = q_model.format_data
            if section is not None and section.section_name:
                extra["section_name"] = section.section_name
            if q_model.source_page_number is not None:
                extra["source_page"] = str(q_model.source_page_number)
            if stored_file.sha256_checksum:
                extra["source_sha256"] = stored_file.sha256_checksum
            if pq.internal_choice_group:
                extra["internal_choice_group"] = pq.internal_choice_group

            exp_obj = explanation_by_qid.get(q_model.question_id)
            if exp_obj is not None and exp_obj.solution_markdown:
                extra["explanation"] = clean_text(exp_obj.solution_markdown)

            pyqs_question = Question(
                id=pyqs_qid,
                type=normalize_question_type(q_model.question_type),
                marks=q_marks,
                text=clean_text(q_model.stem_markdown),
                topic=topic_name,
                options=pyqs_options,
                answer=answer_str,
                assertion=assertion_str,
                reason=reason_str,
                parts=parts,
                concepts=list(concepts_by_qid.get(q_model.question_id, [])),
                extra=extra,
            )

            # Attach via Paper.add() to populate question.source, question.year, and question.paper_id
            paper.add(pyqs_question)

        if only_verified and len(paper.questions) == 0:
            return None

        return paper
