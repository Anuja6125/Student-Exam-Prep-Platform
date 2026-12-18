"""CLI batch runner for Diagram Detection & Asset Management Agent (dry-run by default)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text

from app.core.logging import get_logger, setup_logging
from app.db.session import get_session_factory
from app.ingestion.diagrams import DiagramAgentOrchestrator
from app.storage.s3 import get_s3_client

logger = get_logger(__name__)


def main() -> int:
    setup_logging()
    parser = argparse.ArgumentParser(description="Run Diagram Detection & Asset Management Agent.")
    parser.add_argument("--limit", type=int, default=10, help="Max candidate pages to process.")
    parser.add_argument("--question-id", action="append", default=[], help="Specific question_id(s) to process.")
    parser.add_argument("--execute", action="store_true", help="Upload to S3 and persist DB records (default: dry-run).")
    args = parser.parse_args()

    dry_run = not args.execute
    db = get_session_factory()()
    s3 = get_s3_client()
    orchestrator = DiagramAgentOrchestrator()

    try:
        if args.question_id:
            rows = db.execute(
                text("""
                    SELECT q.question_id, q.stem_markdown, q.raw_file_id, q.source_page_number,
                           sf.primary_source_id, sf.s3_key, sf.original_filename
                    FROM exam_data.questions q
                    JOIN archive_storage.stored_files sf ON sf.file_id = q.raw_file_id
                    WHERE q.question_id::text = ANY(:qids)
                      AND q.raw_file_id IS NOT NULL AND q.source_page_number IS NOT NULL
                    ORDER BY q.raw_file_id, q.source_page_number
                """),
                {"qids": args.question_id},
            ).fetchall()
        else:
            rows = db.execute(
                text("""
                    SELECT q.question_id, q.stem_markdown, q.raw_file_id, q.source_page_number,
                           sf.primary_source_id, sf.s3_key, sf.original_filename
                    FROM exam_data.questions q
                    JOIN archive_storage.stored_files sf ON sf.file_id = q.raw_file_id
                    WHERE q.raw_file_id IS NOT NULL AND q.source_page_number IS NOT NULL
                      AND (
                          q.stem_markdown ILIKE '%figure%' OR q.stem_markdown ILIKE '%diagram%'
                          OR q.stem_markdown ILIKE '%graph%' OR q.stem_markdown ILIKE '%circuit%'
                      )
                    ORDER BY q.raw_file_id, q.source_page_number
                    LIMIT :lim
                """),
                {"lim": args.limit * 3},
            ).fetchall()

        # Group by (raw_file_id, source_page_number)
        pages: dict[tuple, dict] = {}
        for r in rows:
            key = (r.raw_file_id, int(r.source_page_number))
            if key not in pages:
                if len(pages) >= args.limit and not args.question_id:
                    continue
                pages[key] = {
                    "raw_file_id": r.raw_file_id,
                    "primary_source_id": r.primary_source_id,
                    "s3_key": r.s3_key,
                    "original_filename": r.original_filename,
                    "page_number": int(r.source_page_number),
                    "questions": [],
                }
            pages[key]["questions"].append(
                {"question_id": str(r.question_id), "stem_markdown": r.stem_markdown or ""}
            )

        pdf_cache: dict[str, bytes] = {}
        totals = {"pages": 0, "detected": 0, "uploaded": 0, "skipped": 0, "rejected": 0, "failures": 0}

        for p in pages.values():
            if p["s3_key"] not in pdf_cache:
                pdf_cache[p["s3_key"]] = s3.client.get_object(
                    Bucket=s3.bucket_name, Key=p["s3_key"]
                )["Body"].read()
            res = orchestrator.process_page(
                db,
                pdf_bytes=pdf_cache[p["s3_key"]],
                raw_file_id=p["raw_file_id"],
                primary_source_id=p["primary_source_id"],
                source_page_number=p["page_number"],
                questions=p["questions"],
                dry_run=dry_run,
            )
            totals["pages"] += res.pages_inspected
            totals["detected"] += res.diagrams_detected
            totals["uploaded"] += res.assets_uploaded
            totals["skipped"] += res.assets_skipped_idempotent
            totals["rejected"] += res.assets_rejected_quality
            totals["failures"] += len(res.failures)
            logger.info(
                "%s p.%d (q=%d): detected=%d, uploaded=%d, skipped=%d, rejected=%d, failures=%s",
                p["original_filename"],
                p["page_number"],
                len(p["questions"]),
                res.diagrams_detected,
                res.assets_uploaded,
                res.assets_skipped_idempotent,
                res.assets_rejected_quality,
                res.failures,
            )

        print(f"BATCH_SUMMARY (dry_run={dry_run}): {totals}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
