"""Phase 15: Permanent End-to-End Integration Test (PDF -> Extraction -> Critic -> Supabase Commit -> Join Verification -> Idempotency)."""

import hashlib
import json
from pathlib import Path
import sys
import uuid

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.ingestion.critic import CriticSolverAgent
from app.ingestion.extraction import DataExtractionAgent
from app.ingestion.transformers import (
    QuestionTransformationAgent,
    TransformationMetadataInput,
)
from app.models import (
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
    StorageSource,
    StoredFile,
    Subject,
)
from app.services.exam_data_service import ExtractionDatabaseLoader
from scripts.run_real_pdf_extraction import _ResilientGeminiAdapter

ALL_MODELS = [
    ("archive_storage.sources", StorageSource),
    ("archive_storage.stored_files", StoredFile),
    ("exam_data.exam_categories", ExamCategory),
    ("exam_data.exams", Exam),
    ("exam_data.exam_sessions", ExamSession),
    ("exam_data.exam_papers", ExamPaper),
    ("exam_data.paper_sections", PaperSection),
    ("exam_data.subjects", Subject),
    ("exam_data.chapters", Chapter),
    ("exam_data.micro_concepts", MicroConcept),
    ("exam_data.shared_contexts", SharedContext),
    ("exam_data.questions", Question),
    ("exam_data.paper_questions", PaperQuestion),
    ("exam_data.question_options", QuestionOption),
    ("exam_data.question_explanations", QuestionExplanation),
    ("exam_data.question_micro_concepts", QuestionMicroConcept),
    ("exam_data.answer_keys", AnswerKey),
    ("exam_data.answer_key_entries", AnswerKeyEntry),
]


def _get_table_counts(session) -> dict[str, int]:
    counts: dict[str, int] = {}
    for label, model in ALL_MODELS:
        counts[label] = int(session.execute(select(func.count()).select_from(model)).scalar_one())
    return counts


def main() -> int:
    pdf_path = BACKEND_DIR / "Physics-SQP.pdf"
    out_path = BACKEND_DIR / "sample_data" / "phase15_e2e_extraction_result.json"
    latest_path = BACKEND_DIR / "sample_data" / "extraction_result.json"

    if not pdf_path.exists():
        print(f"ERROR: Missing {pdf_path}")
        return 1

    # 1. Compute real SHA-256 and deterministic S3 provenance for Physics-SQP.pdf
    pdf_bytes = pdf_path.read_bytes()
    real_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    settings = get_settings()
    s3_bucket = settings.s3_bucket_name or "exam-prep-datalake-c259b675"
    s3_key = f"raw/school-board/cbse-class-12/2024/physics/sqp/{real_sha256[:12]}_Physics-SQP.pdf"
    raw_file_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:raw:{s3_bucket}:{s3_key}:{real_sha256}"))

    # Pass only real S3 file provenance; leave exam metadata to be extracted from the PDF
    caller_provenance = TransformationMetadataInput(
        raw_file_id=raw_file_id,
        s3_bucket=s3_bucket,
        s3_key=s3_key,
        raw_sha256=real_sha256,
    )

    raw_key = (settings.gemini_api_key or "").strip()
    active_model = "gemini-3.6-flash"
    adapter = _ResilientGeminiAdapter(raw_key)
    transformer = QuestionTransformationAgent(
        api_key=raw_key, model_name=active_model, genai_client=adapter
    )
    critic = CriticSolverAgent(
        api_key=raw_key, model_name=active_model, genai_client=adapter
    )
    agent = DataExtractionAgent(transformer=transformer, critic=critic)

    print("=== STEP 3: EXECUTING FRESH REAL PDF EXTRACTION PIPELINE ===")
    print(f"PDF: {pdf_path.name} ({len(pdf_bytes):,} bytes) | SHA-256: {real_sha256}")
    result = agent.extract_from_bytes(
        content=pdf_bytes,
        filename=pdf_path.name,
        caller_metadata=caller_provenance,
        run_critic=True,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False)
    out_path.write_text(serialized, encoding="utf-8")
    latest_path.write_text(serialized, encoding="utf-8")
    print(f"Extraction Status: {result.status} | Mode: {result.extraction_mode} | Route: {result.route_taken}")
    print(f"Extracted Questions: {len(result.questions)} | Rejected: {len(result.rejected_items)} | Critic Checked: {len(result.critic_verifications)}")

    if result.status == "error" or not result.questions:
        print(f"ERROR: Extraction failed or produced 0 questions: {result.errors}")
        return 1

    # 2. Step 4: Permanently Load Records into Supabase
    print("\n=== STEP 4: PERMANENT DATABASE LOADING INTO SUPABASE ===")
    session_factory = get_session_factory()
    loader = ExtractionDatabaseLoader()

    with session_factory() as db_session:
        before_counts = _get_table_counts(db_session)
        load_summary_1 = loader.load_extraction_result(db_session, result)
        db_session.commit()
        after_load_1_counts = _get_table_counts(db_session)

    print("Load #1 Summary:", load_summary_1.model_dump_json(indent=2))
    print("\nRecords Permanently Inserted by Table (Load #1 Delta vs Total):")
    for tbl, total in after_load_1_counts.items():
        delta = total - before_counts[tbl]
        print(f"  {tbl:36s} : +{delta:<3d} (total in DB: {total})")

    # 3. Step 5: Verify Persisted Database Records via Multi-Table Joins
    print("\n=== STEP 5: VERIFYING DATABASE RECORDS & RELATIONSHIPS VIA SQL JOINS ===")
    with session_factory() as verify_session:
        stmt = (
            select(
                ExamCategory.code.label("category_code"),
                Exam.code.label("exam_code"),
                ExamSession.exam_year,
                ExamSession.exam_stage,
                ExamPaper.paper_id,
                ExamPaper.title.label("paper_title"),
                PaperSection.section_name,
                PaperQuestion.question_number,
                PaperQuestion.display_order,
                Question.question_id,
                Question.question_type,
                Question.stem_markdown,
                Question.has_latex,
                Question.source_page_number,
                Question.validation_status,
                Question.validation_issues,
                StoredFile.s3_bucket,
                StoredFile.s3_key,
                StoredFile.sha256_checksum,
            )
            .join(Exam, Exam.category_id == ExamCategory.category_id)
            .join(ExamSession, ExamSession.exam_id == Exam.exam_id)
            .join(ExamPaper, ExamPaper.session_id == ExamSession.session_id)
            .join(PaperQuestion, PaperQuestion.paper_id == ExamPaper.paper_id)
            .join(PaperSection, PaperSection.section_id == PaperQuestion.section_id)
            .join(Question, Question.question_id == PaperQuestion.question_id)
            .join(StoredFile, StoredFile.file_id == Question.raw_file_id)
            .where(ExamPaper.paper_id == load_summary_1.paper_id)
            .order_by(PaperQuestion.display_order)
        )
        joined_rows = verify_session.execute(stmt).all()
        print(f"Joined Questions Retrieved for Paper {load_summary_1.paper_id}: {len(joined_rows)}")

        for r in joined_rows:
            opts = (
                verify_session.execute(
                    select(QuestionOption)
                    .where(QuestionOption.question_id == r.question_id)
                    .order_by(QuestionOption.display_order)
                )
                .scalars()
                .all()
            )
            has_critic = any(
                isinstance(i, dict) and "critic_verification" in i
                for i in (r.validation_issues or [])
            )
            print(
                f"  - Q#{r.question_number:<5s} | page={r.source_page_number} | opts={len(opts)} | "
                f"status={r.validation_status:<10s} | critic_saved={has_critic} | "
                f"s3_sha256={r.sha256_checksum[:12]}... | stem={r.stem_markdown[:55]!r}"
            )

    # 4. Step 6: Verify Idempotency (Second Load with Same Extraction Result)
    print("\n=== STEP 6: VERIFYING IDEMPOTENCY (SECOND LOAD) ===")
    with session_factory() as idemp_session:
        load_summary_2 = loader.load_extraction_result(idemp_session, result)
        idemp_session.commit()
        after_load_2_counts = _get_table_counts(idemp_session)

    print("Load #2 Summary:", load_summary_2.model_dump_json(indent=2))
    counts_identical = after_load_1_counts == after_load_2_counts
    print(f"Table Counts Identical After Second Load: {counts_identical}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
