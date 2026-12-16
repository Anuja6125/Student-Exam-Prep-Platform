"""CLI runner to safely restore missing JEE Main PDFs to S3 (dry-run by default)."""

from __future__ import annotations

import argparse
import sys

from app.core.logging import get_logger, setup_logging
from app.db.session import get_session_factory
from app.services.pdf_recovery_service import PDFRecoveryService


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restore missing JEE Main PDFs to S3.")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Perform actual S3 uploads and database metadata updates (default is dry-run).",
    )
    args = parser.parse_args(argv)
    dry_run = not args.execute

    setup_logging("INFO")
    logger = get_logger(__name__)
    service = PDFRecoveryService()
    session_factory = get_session_factory()

    with session_factory() as db:
        preflight = service.run_preflight(db)
        print(
            f"Preflight: total={preflight.total_db_records}, matched={preflight.matched_count}, "
            f"missing={len(preflight.missing_local)}, ambiguous={len(preflight.ambiguous_local)}, "
            f"unreadable={len(preflight.empty_or_unreadable)}"
        )
        if not preflight.is_valid:
            logger.error("Preflight failed. Aborting.")
            return 1

        summary = service.restore_pdfs(db, preflight, dry_run=dry_run)
        print(
            f"Summary (dry_run={summary.dry_run}): total={summary.total_items}, "
            f"uploaded={summary.uploaded}, skipped_verified={summary.skipped_verified}, "
            f"mismatches={len(summary.checksum_mismatches)}, failed={len(summary.failed)}, "
            f"db_updated={summary.db_updated}"
        )
        return 0 if not summary.failed and not summary.checksum_mismatches else 1


if __name__ == "__main__":
    sys.exit(main())
