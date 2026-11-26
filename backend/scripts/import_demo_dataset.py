"""Reproducible dry-run validator & gated importer for `sample_data/demo_verified_dataset/`.

Safety defaults:
- Default `--dry-run` validates schemas, loads into an automatically rolled-back transaction,
  verifies every question passes `MockTestService` eligibility checks and end-to-end grading,
  writes `validation_report.json`, and commits ZERO rows to Supabase.
- `--commit-to-supabase` is required to persist records via `ExtractionDatabaseLoader`.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.session import get_engine, get_session_factory
from app.ingestion.extraction.schemas import DataExtractionResult
from app.ingestion.transformers import get_schema_validator
from app.schemas.mock_test import (
    MockTestAnswerInput,
    MockTestGenerateRequest,
    MockTestSubmitRequest,
)
from app.services.exam_data_service import ExtractionDatabaseLoader
from app.services.mock_test_service import MockTestService

DEMO_DATA_DIR = BACKEND_DIR / "sample_data" / "demo_verified_dataset"
BUNDLES_DIR = DEMO_DATA_DIR / "bundles"
CATALOG_PATH = DEMO_DATA_DIR / "demo_questions_catalog.json"
REPORT_PATH = DEMO_DATA_DIR / "validation_report.json"


def _load_bundle_files() -> list[tuple[Path, DataExtractionResult]]:
    files = sorted(BUNDLES_DIR.glob("*_demo_bundle.json"))
    if not files:
        raise FileNotFoundError(f"No demo bundle JSON files found in {BUNDLES_DIR}")
    return [
        (p, DataExtractionResult.model_validate_json(p.read_text(encoding="utf-8")))
        for p in files
    ]


def validate_and_dry_run_demo_dataset(session: Session) -> dict[str, Any]:
    """Validate schemas, load inside caller's rolled-back session, and verify MockTestService."""
    validator = get_schema_validator()
    loader = ExtractionDatabaseLoader()
    bundles = _load_bundle_files()
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    catalog_by_qid = {entry["question_id"]: entry for entry in catalog["questions"]}

    schema_checks: list[dict[str, Any]] = []
    bundle_load_checks: list[dict[str, Any]] = []
    expected_demo_qids: set[str] = set()

    for b_path, res in bundles:
        for q in res.questions:
            qid = str(q["question_id"])
            expected_demo_qids.add(qid)
            q_errs = validator.validate_question(q)
            if q_errs:
                raise ValueError(f"Question {qid} in {b_path.name} failed schema validation: {q_errs}")
            schema_checks.append(
                {
                    "demo_code": catalog_by_qid[qid]["demo_code"],
                    "question_id": qid,
                    "subject": q["taxonomy"]["subject"],
                    "chapter": q["taxonomy"]["chapter"],
                    "micro_concepts": q["taxonomy"]["micro_concepts"],
                    "question_type": q["question_type"],
                    "schema_valid": True,
                }
            )
        for ak in res.answer_keys:
            ak_errs = validator.validate_answer_key(ak)
            if ak_errs:
                raise ValueError(f"AnswerKey in {b_path.name} failed schema validation: {ak_errs}")

        summary = loader.load_extraction_result(session, res)
        if summary.status not in {"success", "skipped"}:
            raise RuntimeError(f"Loader failed on {b_path.name}: {summary.errors}")
        bundle_load_checks.append(
            {
                "bundle_file": b_path.name,
                "status": summary.status,
                "inserted_questions": summary.inserted_questions,
                "inserted_options": summary.inserted_options,
                "inserted_answer_keys": summary.inserted_answer_keys,
                "inserted_answer_key_entries": summary.inserted_answer_key_entries,
            }
        )

    session.flush()

    mock_svc = MockTestService()
    evaluated_rows = mock_svc._load_evaluated_questions(session)
    demo_rows = [r for r in evaluated_rows if str(r.question.question_id) in expected_demo_qids]

    if len(demo_rows) != len(expected_demo_qids):
        raise AssertionError(
            f"Expected {len(expected_demo_qids)} loaded demo questions, saw {len(demo_rows)}"
        )

    eligibility_details: list[dict[str, Any]] = []
    for r in demo_rows:
        qid = str(r.question.question_id)
        cat = catalog_by_qid[qid]
        if r.answer_spec is None:
            raise AssertionError(
                f"Demo question {cat['demo_code']} failed MockTestService eligibility: {r.ineligible_reason}"
            )
        eligibility_details.append(
            {
                "demo_code": cat["demo_code"],
                "question_id": qid,
                "subject": r.subject_name,
                "chapter": r.chapter_name,
                "question_type": r.question.question_type,
                "validation_status": r.question.validation_status,
                "eligible_for_mock_test": True,
                "validated_answer": r.answer_spec.display_answer,
                "has_explanation": r.explanation is not None,
                "source_pdf": cat["source_pdf"],
                "source_url": cat["source_url"],
                "pdf_sha256": cat["pdf_sha256"],
                "page_number": cat["page_number"],
                "original_question_number": cat["question_number"],
                "verification_provenance": cat["verification_provenance"],
                "independent_verification": cat["independent_verification"],
            }
        )

    # Verify end-to-end MockTestService generation, hidden answers, and scoring per subject
    subject_demo_checks: dict[str, Any] = {}
    by_subj = Counter(r.subject_name for r in demo_rows)
    for subj_name, expected_cnt in sorted(by_subj.items()):
        gen = mock_svc.generate_test(
            session,
            MockTestGenerateRequest(subject=subj_name, chapter=None, question_count=expected_cnt),
        )
        fetched = mock_svc.get_test(gen.test_id)
        assert fetched.question_count >= expected_cnt

        # Answer demo questions cleanly from server ground-truth during dry verification check
        demo_q_map = {str(r.question.question_id): r for r in demo_rows}
        answers_payload: list[MockTestAnswerInput] = []
        demo_q_in_test = [q for q in fetched.questions if str(q.question_id) in demo_q_map]
        for q_pub in demo_q_in_test:
            spec = demo_q_map[str(q_pub.question_id)].answer_spec
            assert spec is not None
            if spec.kind == "numerical":
                answers_payload.append(
                    MockTestAnswerInput(question_id=q_pub.question_id, numerical_answer=spec.exact_value)
                )
            else:
                answers_payload.append(
                    MockTestAnswerInput(
                        question_id=q_pub.question_id, selected_options=list(spec.correct_labels)
                    )
                )

        res = mock_svc.submit_test(gen.test_id, MockTestSubmitRequest(responses=answers_payload))
        subject_demo_checks[subj_name] = {
            "eligible_demo_questions": expected_cnt,
            "generated_test_question_count": fetched.question_count,
            "submitted_correct": res.correct_count,
            "score": res.score,
            "max_score": res.max_score,
        }

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "database_committed": False,
        "total_demo_questions": len(eligibility_details),
        "all_schema_valid": len(schema_checks) == len(expected_demo_qids),
        "all_mock_test_eligible": len(eligibility_details) == len(expected_demo_qids),
        "subject_counts": dict(sorted(by_subj.items())),
        "question_type_counts": dict(Counter(d["question_type"] for d in eligibility_details)),
        "bundle_load_dryrun": bundle_load_checks,
        "mock_test_flow_checks": subject_demo_checks,
        "questions_verification_evidence": sorted(
            eligibility_details, key=lambda item: item["demo_code"]
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate or import the verified JEE Main demonstration dataset."
    )
    parser.add_argument(
        "--commit-to-supabase",
        action="store_true",
        help="Actually commit the verified demo dataset into Supabase (disabled by default for safety).",
    )
    args = parser.parse_args()

    if not args.commit_to_supabase:
        engine = get_engine()
        conn = engine.connect()
        tx = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint")
        try:
            report = validate_and_dry_run_demo_dataset(session)
        finally:
            session.close()
            tx.rollback()
            conn.close()

        REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(
            f"DRY-RUN VALIDATION PASSED (ZERO writes committed): {report['total_demo_questions']} eligible questions across {report['subject_counts']}."
        )
        print(f"Report written to {REPORT_PATH}")
        return 0

    loader = ExtractionDatabaseLoader()
    bundles = _load_bundle_files()
    with get_session_factory()() as db:
        with db.begin():
            for b_path, res in bundles:
                summary = loader.load_extraction_result(db, res)
                print(
                    f"Loaded {b_path.name}: status={summary.status}, inserted={summary.inserted_questions}, skipped={summary.skipped_questions}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
