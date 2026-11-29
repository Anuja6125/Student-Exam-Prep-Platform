"""Phase 14 deterministic database mapping and transactional loading services."""

from decimal import Decimal
import hashlib
import re
from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.ingestion.critic.schemas import CriticVerificationResult
from app.ingestion.extraction.schemas import DataExtractionResult
from app.models.exam_data import (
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
    SharedContext,
    Subject,
)
from app.models.storage import StorageSource, StoredFile
from app.schemas.exam_data import (
    DatabaseLoadSummary,
    MappedAnswerKeyEntryRecord,
    MappedAnswerKeyRecord,
    MappedOptionRecord,
    MappedPaperBundle,
    MappedQuestionRecord,
    MappedSharedContextRecord,
)

logger = get_logger(__name__)

_CATEGORY_DISPLAY: dict[str, str] = {
    "school_board": "School Board Exams",
    "college_entrance": "College Entrance Exams",
    "central_govt": "Central Government Exams",
    "state_govt": "State Government Exams",
}

_MCQ_TYPES = {
    "mcq_single",
    "mcq_multiple",
    "assertion_reason",
    "match_following",
    "multi_statement",
}


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "unassigned"


def _compute_content_hash(stem: str, options: list[dict[str, Any]]) -> str:
    norm_stem = re.sub(r"\s+", " ", stem.strip().lower())
    norm_opts = "|".join(
        f"{str(o.get('label', '')).strip().upper()}:{re.sub(r'\s+', ' ', str(o.get('text', '')).strip().lower())}"
        for o in options
    )
    payload = f"{norm_stem}||{norm_opts}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _parse_uuid_or_deterministic(raw_val: Any, seed: str) -> uuid.UUID:
    if raw_val:
        try:
            u = uuid.UUID(str(raw_val))
            if u != uuid.UUID("00000000-0000-4000-8000-000000000000"):
                return u
        except (ValueError, TypeError):
            pass
    return uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:{seed}")


def _resolve_validation_status(
    q_validation_status: str, critic_res: CriticVerificationResult | None
) -> str:
    if critic_res is None:
        return q_validation_status if q_validation_status in {
            "unverified", "auto_validated", "human_reviewed", "verified", "rejected", "needs_review"
        } else "unverified"
    if critic_res.normalized_status == "verified" or critic_res.verification_status == "verified":
        return "verified"
    if critic_res.normalized_status == "rejected":
        return "rejected"
    return "unverified"


class ExtractionDatabaseMapper:
    """Deterministically maps DataExtractionResult into a database-ready MappedPaperBundle."""

    def map_result(self, result: DataExtractionResult) -> MappedPaperBundle:
        t_in = result.metadata_result.transformation_input
        meta = result.metadata_result
        warnings: list[str] = []

        raw_sha = t_in.raw_sha256
        if not raw_sha or raw_sha == "0" * 64:
            raw_sha = hashlib.sha256(result.original_source.encode("utf-8")).hexdigest()

        raw_file_id = _parse_uuid_or_deterministic(
            t_in.raw_file_id, f"file:{t_in.s3_bucket}:{t_in.s3_key}:{raw_sha}"
        )

        exam_category = meta.exam_category or t_in.exam_category or "college_entrance"
        exam_code = _slugify(meta.exam_name or t_in.exam_name or "unknown-exam")
        exam_year = int(meta.year or t_in.year or 2024)
        subject_name = (meta.subject or t_in.subject or "General").strip()

        # Index Critic verifications by question_id
        critic_by_qid: dict[str, CriticVerificationResult] = {
            v.question_id: v for v in result.critic_verifications
        }

        # 1. Map Shared Contexts
        mapped_contexts: list[MappedSharedContextRecord] = []
        valid_ctx_ids: set[uuid.UUID] = set()
        for idx, ctx in enumerate(result.shared_contexts):
            body = str(ctx.get("body_markdown") or "").strip()
            if not body:
                warnings.append(f"Skipped shared_context[{idx}] with empty body_markdown.")
                continue
            cid = _parse_uuid_or_deterministic(
                ctx.get("context_id"), f"ctx:{raw_file_id}:{idx}:{body[:64]}"
            )
            valid_ctx_ids.add(cid)
            src_ref = ctx.get("source_reference") or {}
            mapped_contexts.append(
                MappedSharedContextRecord(
                    context_id=cid,
                    context_type=str(ctx.get("context_type") or "reading_passage"),
                    title=ctx.get("title"),
                    language_code=str(ctx.get("language") or t_in.language or "en"),
                    body_markdown=body,
                    has_latex=bool(ctx.get("has_latex", False)),
                    tables_json=list(ctx.get("tables") or []),
                    source_page_number=src_ref.get("page_number"),
                )
            )

        # 2. Map Questions & Options
        mapped_questions: list[MappedQuestionRecord] = []
        for idx, q in enumerate(result.questions, start=1):
            content = q.get("content") or {}
            stem = str(content.get("stem") or "").strip()
            if not stem:
                warnings.append(f"Skipped question[{idx}] with empty stem.")
                continue

            q_type = str(q.get("question_type") or "mcq_single")
            raw_opts = list(q.get("options") or [])
            if q_type in _MCQ_TYPES and len(raw_opts) < 2:
                warnings.append(
                    f"Skipped question[{idx}] ('{q_type}') with fewer than 2 options."
                )
                continue

            ec = q.get("exam_context") or {}
            q_num = str(ec.get("question_number") or idx).strip()
            content_hash = _compute_content_hash(stem, raw_opts)
            qid = _parse_uuid_or_deterministic(
                q.get("question_id"), f"q:{raw_file_id}:{q_num}:{content_hash}"
            )

            raw_ctx_id = q.get("context_id")
            ctx_uuid: uuid.UUID | None = None
            if raw_ctx_id:
                candidate_ctx = _parse_uuid_or_deterministic(raw_ctx_id, f"ctx:{raw_ctx_id}")
                if candidate_ctx in valid_ctx_ids:
                    ctx_uuid = candidate_ctx
                else:
                    warnings.append(
                        f"Question '{q_num}' referenced missing context_id '{raw_ctx_id}'; unlinked."
                    )

            ans = dict(q.get("answer") or {"is_dropped": False})
            correct_labels = {
                str(lbl).strip().upper()
                for lbl in (ans.get("correct_option_labels") or [])
            }

            mapped_opts: list[MappedOptionRecord] = []
            for opt_idx, opt in enumerate(raw_opts, start=1):
                lbl = str(opt.get("label") or opt_idx).strip()
                mapped_opts.append(
                    MappedOptionRecord(
                        option_label=lbl,
                        option_text=str(opt.get("text") or ""),
                        is_correct=(lbl.upper() in correct_labels),
                        display_order=opt_idx,
                    )
                )

            tax = q.get("taxonomy") or {}
            q_subj = str(tax.get("subject") or subject_name).strip()
            q_chap = tax.get("chapter")
            q_concepts = [
                str(c).strip()
                for c in (tax.get("micro_concepts") or [])
                if str(c).strip() and str(c).strip().lower() != "unclassified"
            ]

            q_meta = q.get("metadata") or {}
            ms = q_meta.get("marking_scheme") or {}
            pos_marks = Decimal(str(ms.get("positive_marks", 1)))
            neg_marks = Decimal(str(ms.get("negative_marks", 0)))

            val = q.get("validation") or {}
            issues_list: list[Any] = list(val.get("issues") or [])
            critic_res = critic_by_qid.get(str(q.get("question_id"))) or critic_by_qid.get(str(qid))
            if critic_res is not None:
                issues_list.append(
                    {
                        "critic_verification": {
                            "verification_status": critic_res.verification_status,
                            "independent_answer": critic_res.independent_answer,
                            "extracted_answer": critic_res.extracted_answer,
                            "answers_match": critic_res.answers_match,
                            "deterministic_math_check_passed": critic_res.deterministic_math_check_passed,
                            "reasoning_summary": critic_res.reasoning_summary,
                            "requires_human_review": critic_res.requires_human_review,
                            "identified_issues": critic_res.identified_issues,
                        }
                    }
                )

            conf_raw = (
                critic_res.confidence_score
                if (critic_res and critic_res.confidence_score is not None)
                else val.get("confidence_score")
            )
            conf_dec = (
                Decimal(str(round(float(conf_raw), 3)))
                if conf_raw is not None
                else None
            )

            format_data = dict(q.get("format_data") or {})
            if content.get("sub_questions"):
                format_data["sub_questions"] = content["sub_questions"]
            if content.get("tables"):
                format_data["tables"] = content["tables"]

            exp = q.get("explanation") or {}
            src_ref = q.get("source_reference") or {}

            mapped_questions.append(
                MappedQuestionRecord(
                    question_id=qid,
                    context_id=ctx_uuid,
                    question_number=q_num,
                    display_order=idx,
                    section_name=str(ec.get("section_name") or "Section A"),
                    subject_name=q_subj,
                    chapter_name=str(q_chap).strip() if q_chap else None,
                    micro_concepts=q_concepts,
                    question_type=q_type,
                    language_code=str(q.get("language") or t_in.language or "en"),
                    stem_markdown=stem,
                    has_latex=bool(content.get("has_latex", False)),
                    format_data=format_data,
                    answer_payload=ans,
                    difficulty=str(q_meta.get("difficulty") or "medium"),
                    blooms_level=str(q_meta.get("blooms_level") or "understand"),
                    estimated_time_seconds=q_meta.get("estimated_time_seconds"),
                    positive_marks=pos_marks,
                    negative_marks=neg_marks,
                    internal_choice_group=ec.get("internal_choice_group"),
                    content_hash=content_hash,
                    source_page_number=src_ref.get("page_number"),
                    validation_status=_resolve_validation_status(
                        str(val.get("status") or "unverified"), critic_res
                    ),
                    confidence_score=conf_dec,
                    validation_issues=issues_list,
                    options=mapped_opts,
                    explanation_markdown=exp.get("solution_markdown"),
                    explanation_shortcut=exp.get("shortcut_method"),
                    explanation_provenance=exp.get("provenance"),
                )
            )

        # 3. Map Answer Keys
        mapped_keys: list[MappedAnswerKeyRecord] = []
        for idx, ak in enumerate(result.answer_keys):
            ak_id = _parse_uuid_or_deterministic(
                ak.get("answer_key_id"), f"ak:{raw_file_id}:{idx}"
            )
            entries: list[MappedAnswerKeyEntryRecord] = []
            for entry in ak.get("entries") or []:
                q_no = str(entry.get("question_number") or "").strip()
                if not q_no:
                    continue
                entries.append(
                    MappedAnswerKeyEntryRecord(
                        question_number=q_no,
                        is_dropped=bool(entry.get("is_dropped", False)),
                        correct_option_labels=entry.get("correct_option_labels"),
                        numerical_answer=entry.get("numerical_answer"),
                        remarks=entry.get("remarks"),
                    )
                )
            mapped_keys.append(
                MappedAnswerKeyRecord(
                    answer_key_id=ak_id,
                    key_type=str(ak.get("key_type") or "official_final"),
                    is_canonical=bool(ak.get("is_canonical", True)),
                    entries=entries,
                )
            )

        return MappedPaperBundle(
            raw_file_id=raw_file_id,
            s3_bucket=t_in.s3_bucket,
            s3_key=t_in.s3_key,
            s3_version_id=t_in.s3_version_id,
            raw_sha256=raw_sha,
            original_filename=result.original_source or "unnamed.pdf",
            exam_category_code=exam_category,
            exam_code=exam_code,
            exam_name=meta.exam_name or t_in.exam_name or "Unknown Exam",
            exam_year=exam_year,
            exam_stage=meta.exam_stage or t_in.exam_stage,
            shift_name=meta.shift or t_in.shift,
            paper_code=meta.paper_code or t_in.paper_code,
            paper_title=f"{exam_code.upper()} {exam_year} - {subject_name}",
            primary_language=t_in.language or "en",
            subject_name=subject_name,
            shared_contexts=mapped_contexts,
            questions=mapped_questions,
            answer_keys=mapped_keys,
            mapping_warnings=warnings,
        )


class ExtractionDatabaseLoader:
    """Transactional loader persisting DataExtractionResult into PostgreSQL."""

    def __init__(self, mapper: ExtractionDatabaseMapper | None = None) -> None:
        self.mapper = mapper or ExtractionDatabaseMapper()

    def load_extraction_result(
        self, session: Session, result: DataExtractionResult
    ) -> DatabaseLoadSummary:
        bundle = self.mapper.map_result(result)
        return self.load_bundle(session=session, bundle=bundle)

    def load_bundle(
        self, session: Session, bundle: MappedPaperBundle
    ) -> DatabaseLoadSummary:
        warnings = list(bundle.mapping_warnings)
        errors: list[str] = []

        inserted_ctx = 0
        skipped_ctx = 0
        inserted_q = 0
        skipped_q = 0
        failed_q = 0
        inserted_opts = 0
        inserted_ak = 0
        inserted_ak_entries = 0

        try:
            with session.begin_nested():
                # 1. Permanent Storage Source & StoredFile
                stored_file = self._get_or_create_stored_file(session, bundle)

                # 2. Exam Category -> Exam -> Exam Session -> Exam Paper
                category = self._get_or_create_category(session, bundle.exam_category_code)
                exam = self._get_or_create_exam(
                    session, category.category_id, bundle.exam_code, bundle.exam_name, bundle.primary_language
                )
                exam_session = self._get_or_create_session(
                    session,
                    exam.exam_id,
                    bundle.exam_year,
                    bundle.exam_stage,
                    bundle.shift_name,
                    bundle.paper_code,
                )
                paper = self._get_or_create_paper(
                    session, exam_session.session_id, stored_file.file_id, bundle
                )

                # 3. Shared Contexts
                for ctx_rec in bundle.shared_contexts:
                    existing_ctx = session.get(SharedContext, ctx_rec.context_id)
                    if existing_ctx is not None:
                        skipped_ctx += 1
                        continue
                    session.add(
                        SharedContext(
                            context_id=ctx_rec.context_id,
                            context_type=ctx_rec.context_type,
                            title=ctx_rec.title,
                            language_code=ctx_rec.language_code,
                            body_markdown=ctx_rec.body_markdown,
                            has_latex=ctx_rec.has_latex,
                            tables_json=ctx_rec.tables_json,
                            source_file_id=stored_file.file_id,
                            source_page_number=ctx_rec.source_page_number,
                        )
                    )
                    inserted_ctx += 1
                session.flush()

                # 4. Sections, Questions, Options, Explanations, Taxonomy
                section_cache: dict[str, PaperSection] = {}
                q_num_to_id: dict[str, uuid.UUID] = {}

                for q_rec in bundle.questions:
                    # Check duplicate placement on this paper
                    existing_pq = session.execute(
                        select(PaperQuestion).where(
                            PaperQuestion.paper_id == paper.paper_id,
                            PaperQuestion.question_number == q_rec.question_number,
                        )
                    ).scalar_one_or_none()
                    if existing_pq is not None:
                        skipped_q += 1
                        q_num_to_id[q_rec.question_number] = existing_pq.question_id
                        continue

                    subject = self._get_or_create_subject(session, q_rec.subject_name)
                    chapter_id: uuid.UUID | None = None
                    if q_rec.chapter_name:
                        chapter = self._get_or_create_chapter(
                            session, subject.subject_id, q_rec.chapter_name
                        )
                        chapter_id = chapter.chapter_id

                    sec = section_cache.get(q_rec.section_name)
                    if sec is None:
                        sec = self._get_or_create_section(
                            session,
                            paper.paper_id,
                            q_rec.section_name,
                            len(section_cache) + 1,
                            subject.subject_id,
                            q_rec.positive_marks,
                            q_rec.negative_marks,
                        )
                        section_cache[q_rec.section_name] = sec

                    existing_q = session.get(Question, q_rec.question_id)
                    if existing_q is None:
                        existing_q = session.execute(
                            select(Question).where(
                                Question.raw_file_id == stored_file.file_id,
                                Question.content_hash == q_rec.content_hash,
                            )
                        ).scalar_one_or_none()

                    if existing_q is not None:
                        skipped_q += 1
                        q_num_to_id[q_rec.question_number] = existing_q.question_id
                        continue

                    new_q = Question(
                        question_id=q_rec.question_id,
                        context_id=q_rec.context_id,
                        subject_id=subject.subject_id,
                        chapter_id=chapter_id,
                        question_type=q_rec.question_type,
                        language_code=q_rec.language_code,
                        stem_markdown=q_rec.stem_markdown,
                        has_latex=q_rec.has_latex,
                        format_data=q_rec.format_data,
                        answer_payload=q_rec.answer_payload,
                        difficulty=q_rec.difficulty,
                        blooms_level=q_rec.blooms_level,
                        estimated_time_seconds=q_rec.estimated_time_seconds,
                        content_hash=q_rec.content_hash,
                        raw_file_id=stored_file.file_id,
                        source_page_number=q_rec.source_page_number,
                        validation_status=q_rec.validation_status,
                        confidence_score=q_rec.confidence_score,
                        validation_issues=q_rec.validation_issues,
                    )
                    session.add(new_q)
                    session.flush()

                    session.add(
                        PaperQuestion(
                            paper_id=paper.paper_id,
                            section_id=sec.section_id,
                            question_id=new_q.question_id,
                            question_number=q_rec.question_number,
                            display_order=q_rec.display_order,
                            internal_choice_group=q_rec.internal_choice_group,
                            positive_marks_override=q_rec.positive_marks,
                            negative_marks_override=q_rec.negative_marks,
                        )
                    )

                    for opt in q_rec.options:
                        session.add(
                            QuestionOption(
                                question_id=new_q.question_id,
                                option_label=opt.option_label,
                                option_text=opt.option_text,
                                is_correct=opt.is_correct,
                                display_order=opt.display_order,
                            )
                        )
                        inserted_opts += 1

                    if q_rec.explanation_markdown:
                        session.add(
                            QuestionExplanation(
                                question_id=new_q.question_id,
                                solution_markdown=q_rec.explanation_markdown,
                                shortcut_method=q_rec.explanation_shortcut,
                                provenance=q_rec.explanation_provenance or "official",
                                is_primary=True,
                            )
                        )

                    if q_rec.micro_concepts:
                        ensured_chapter_id = chapter_id
                        if ensured_chapter_id is None:
                            default_ch = self._get_or_create_chapter(
                                session, subject.subject_id, "General"
                            )
                            ensured_chapter_id = default_ch.chapter_id
                        for c_idx, concept_name in enumerate(q_rec.micro_concepts):
                            mc = self._get_or_create_micro_concept(
                                session, ensured_chapter_id, concept_name
                            )
                            session.add(
                                QuestionMicroConcept(
                                    question_id=new_q.question_id,
                                    micro_concept_id=mc.micro_concept_id,
                                    is_primary=(c_idx == 0),
                                )
                            )

                    inserted_q += 1
                    q_num_to_id[q_rec.question_number] = new_q.question_id

                session.flush()

                # 5. Answer Keys & Entries
                for ak_rec in bundle.answer_keys:
                    existing_ak = session.get(AnswerKey, ak_rec.answer_key_id)
                    if existing_ak is not None:
                        continue
                    ak_row = AnswerKey(
                        answer_key_id=ak_rec.answer_key_id,
                        paper_id=paper.paper_id,
                        key_type=ak_rec.key_type,
                        is_canonical=ak_rec.is_canonical,
                        source_file_id=stored_file.file_id,
                    )
                    session.add(ak_row)
                    session.flush()
                    inserted_ak += 1

                    for entry_rec in ak_rec.entries:
                        target_qid = q_num_to_id.get(entry_rec.question_number)
                        if target_qid is None:
                            warnings.append(
                                f"Skipped answer key entry for unmatched question '{entry_rec.question_number}'."
                            )
                            continue
                        session.add(
                            AnswerKeyEntry(
                                answer_key_id=ak_row.answer_key_id,
                                question_id=target_qid,
                                is_dropped=entry_rec.is_dropped,
                                correct_option_labels=entry_rec.correct_option_labels,
                                numerical_answer=entry_rec.numerical_answer,
                                remarks=entry_rec.remarks,
                            )
                        )
                        inserted_ak_entries += 1

                session.flush()
        except Exception as exc:
            logger.exception("Database loading failed; rolled back transaction.")
            errors.append(f"{exc.__class__.__name__}: {exc}")
            return DatabaseLoadSummary(
                status="error",
                warnings=warnings,
                errors=errors,
            )

        if inserted_q == 0 and skipped_q > 0:
            status = "skipped"
        elif failed_q > 0:
            status = "partial"
        else:
            status = "success"

        return DatabaseLoadSummary(
            paper_id=paper.paper_id,
            raw_file_id=stored_file.file_id,
            inserted_shared_contexts=inserted_ctx,
            skipped_shared_contexts=skipped_ctx,
            inserted_questions=inserted_q,
            skipped_questions=skipped_q,
            failed_questions=failed_q,
            inserted_options=inserted_opts,
            inserted_answer_keys=inserted_ak,
            inserted_answer_key_entries=inserted_ak_entries,
            status=status,
            warnings=warnings,
            errors=errors,
        )

    def _get_or_create_stored_file(
        self, session: Session, bundle: MappedPaperBundle
    ) -> StoredFile:
        existing = session.get(StoredFile, bundle.raw_file_id)
        if existing is not None:
            return existing
        by_key = session.execute(
            select(StoredFile).where(
                StoredFile.s3_bucket == bundle.s3_bucket,
                StoredFile.s3_key == bundle.s3_key,
            )
        ).scalar_one_or_none()
        if by_key is not None:
            return by_key

        source = StorageSource(
            source_name=bundle.paper_title,
            source_type="pdf",
            original_filename=bundle.original_filename,
            exam_category=bundle.exam_category_code,
            exam_name=bundle.exam_code,
            exam_year=bundle.exam_year,
            subject=bundle.subject_name,
            paper_or_shift=bundle.shift_name or bundle.paper_code,
        )
        session.add(source)
        session.flush()

        sf = StoredFile(
            file_id=bundle.raw_file_id,
            primary_source_id=source.source_id,
            s3_bucket=bundle.s3_bucket,
            s3_key=bundle.s3_key,
            s3_version_id=bundle.s3_version_id,
            storage_layer="raw",
            original_filename=bundle.original_filename,
            mime_type="application/pdf",
            file_extension="pdf",
            file_size_bytes=0,
            sha256_checksum=bundle.raw_sha256,
            file_status="active",
        )
        session.add(sf)
        session.flush()
        return sf

    def _get_or_create_category(self, session: Session, code: str) -> ExamCategory:
        row = session.execute(
            select(ExamCategory).where(ExamCategory.code == code)
        ).scalar_one_or_none()
        if row is not None:
            return row
        row = ExamCategory(
            code=code,
            display_name=_CATEGORY_DISPLAY.get(code, code.replace("_", " ").title()),
        )
        session.add(row)
        session.flush()
        return row

    def _get_or_create_exam(
        self,
        session: Session,
        category_id: uuid.UUID,
        code: str,
        name: str,
        lang: str,
    ) -> Exam:
        row = session.execute(select(Exam).where(Exam.code == code)).scalar_one_or_none()
        if row is not None:
            return row
        row = Exam(
            category_id=category_id,
            code=code,
            name=name,
            default_language=lang,
        )
        session.add(row)
        session.flush()
        return row

    def _get_or_create_session(
        self,
        session: Session,
        exam_id: uuid.UUID,
        year: int,
        stage: str | None,
        shift: str | None,
        set_code: str | None,
    ) -> ExamSession:
        row = session.execute(
            select(ExamSession).where(
                ExamSession.exam_id == exam_id,
                ExamSession.exam_year == year,
                ExamSession.exam_stage.is_(stage) if stage is None else ExamSession.exam_stage == stage,
                ExamSession.shift_name.is_(shift) if shift is None else ExamSession.shift_name == shift,
                ExamSession.set_code.is_(set_code) if set_code is None else ExamSession.set_code == set_code,
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
        row = ExamSession(
            exam_id=exam_id,
            exam_year=year,
            exam_stage=stage,
            shift_name=shift,
            set_code=set_code,
        )
        session.add(row)
        session.flush()
        return row

    def _get_or_create_paper(
        self,
        session: Session,
        session_id: uuid.UUID,
        raw_file_id: uuid.UUID,
        bundle: MappedPaperBundle,
    ) -> ExamPaper:
        row = session.execute(
            select(ExamPaper).where(
                ExamPaper.session_id == session_id,
                ExamPaper.raw_file_id == raw_file_id,
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
        row = ExamPaper(
            session_id=session_id,
            paper_code=bundle.paper_code,
            title=bundle.paper_title,
            primary_language=bundle.primary_language,
            raw_file_id=raw_file_id,
        )
        session.add(row)
        session.flush()
        return row

    def _get_or_create_section(
        self,
        session: Session,
        paper_id: uuid.UUID,
        section_name: str,
        section_order: int,
        subject_id: uuid.UUID,
        pos_marks: Decimal,
        neg_marks: Decimal,
    ) -> PaperSection:
        row = session.execute(
            select(PaperSection).where(
                PaperSection.paper_id == paper_id,
                PaperSection.section_name == section_name,
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
        row = PaperSection(
            paper_id=paper_id,
            section_name=section_name,
            section_order=section_order,
            subject_id=subject_id,
            positive_marks=pos_marks,
            negative_marks=neg_marks,
        )
        session.add(row)
        session.flush()
        return row

    def _get_or_create_subject(self, session: Session, name: str) -> Subject:
        code = _slugify(name)
        row = session.execute(select(Subject).where(Subject.code == code)).scalar_one_or_none()
        if row is not None:
            return row
        row = Subject(code=code, name=name)
        session.add(row)
        session.flush()
        return row

    def _get_or_create_chapter(
        self, session: Session, subject_id: uuid.UUID, name: str
    ) -> Chapter:
        clean_name = name.strip()
        row = session.execute(
            select(Chapter).where(
                Chapter.subject_id == subject_id,
                func.lower(func.trim(Chapter.name)) == clean_name.casefold(),
            )
        ).scalars().first()
        if row is not None:
            return row
        row = Chapter(subject_id=subject_id, name=clean_name)
        session.add(row)
        session.flush()
        return row

    def _get_or_create_micro_concept(
        self, session: Session, chapter_id: uuid.UUID, name: str
    ) -> MicroConcept:
        row = session.execute(
            select(MicroConcept).where(
                MicroConcept.chapter_id == chapter_id,
                MicroConcept.name == name,
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
        row = MicroConcept(chapter_id=chapter_id, name=name)
        session.add(row)
        session.flush()
        return row
