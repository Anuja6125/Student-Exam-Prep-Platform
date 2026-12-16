"""Task 3A: Safe 5-page Pilot Runner for DiagramExtractionService (dry-run by default)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import sys
import tempfile
from typing import Any
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logging import get_logger, setup_logging
from app.db.session import get_session_factory
from app.services.diagram_extraction_service import DiagramExtractionService, RenderedAsset
from app.storage.s3 import get_s3_client

CANDIDATE_DIAGRAM_REGEX = re.compile(
    r"\b(diagram|figure|fig\.|graph|circuit|plot|chart|shown below|given below|adjacent|shaded)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PilotPageTarget:
    """A candidate (raw_file_id, source_page_number) page with its flagged questions."""

    raw_file_id: uuid.UUID
    primary_source_id: uuid.UUID
    s3_bucket: str
    s3_key: str
    source_page_number: int
    questions: list[tuple[uuid.UUID, str]]  # (question_id, stem_markdown)


def select_pilot_pages(db: Session, limit: int = 5) -> list[PilotPageTarget]:
    """Select `limit` representative candidate pages, including at least one shared page."""
    rows = db.execute(
        text(
            """
            SELECT q.question_id, q.raw_file_id, q.source_page_number, q.stem_markdown,
                   sf.primary_source_id, sf.s3_bucket, sf.s3_key
            FROM exam_data.questions q
            JOIN archive_storage.stored_files sf ON q.raw_file_id = sf.file_id
            WHERE q.raw_file_id IS NOT NULL AND q.source_page_number IS NOT NULL
            ORDER BY q.raw_file_id, q.source_page_number, q.question_id
            """
        )
    ).fetchall()

    grouped: dict[tuple[uuid.UUID, int], PilotPageTarget] = {}
    for r in rows:
        stem = r.stem_markdown or ""
        if not CANDIDATE_DIAGRAM_REGEX.search(stem):
            continue
        key = (r.raw_file_id, int(r.source_page_number))
        if key not in grouped:
            grouped[key] = PilotPageTarget(
                raw_file_id=r.raw_file_id,
                primary_source_id=r.primary_source_id,
                s3_bucket=r.s3_bucket,
                s3_key=r.s3_key,
                source_page_number=int(r.source_page_number),
                questions=[],
            )
        grouped[key].questions.append((r.question_id, stem))

    shared = [t for t in grouped.values() if len(t.questions) > 1]
    single = [t for t in grouped.values() if len(t.questions) == 1]

    selected: list[PilotPageTarget] = []
    if shared:
        selected.append(shared[0])
    for t in single:
        if len(selected) >= limit:
            break
        selected.append(t)
    for t in shared[1:]:
        if len(selected) >= limit:
            break
        selected.append(t)
    return selected


def run_pilot(
    db: Session,
    *,
    dry_run: bool = True,
    limit: int = 5,
    s3_client: Any | None = None,
    extraction_service: DiagramExtractionService | None = None,
) -> dict[str, Any]:
    """Execute or dry-run diagram extraction on `limit` representative candidate pages."""
    logger = get_logger(__name__)
    s3 = s3_client or get_s3_client()._client
    svc = extraction_service or DiagramExtractionService(s3_boto_client=s3)

    targets = select_pilot_pages(db, limit=limit)
    total_regions = 0
    total_uploaded = 0
    total_skipped = 0
    total_db_created = 0
    failures: list[str] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        for idx, target in enumerate(targets, 1):
            local_pdf = tmp_root / f"{target.raw_file_id}.pdf"
            if not local_pdf.exists():
                obj = s3.get_object(Bucket=target.s3_bucket, Key=target.s3_key)
                local_pdf.write_bytes(obj["Body"].read())

            doc = svc.open_pdf(local_pdf)
            rendered: list[RenderedAsset] = []
            try:
                page = svc.get_page(doc, target.source_page_number)
                for q_idx, (qid, stem) in enumerate(target.questions):
                    next_stem = (
                        target.questions[q_idx + 1][1]
                        if q_idx + 1 < len(target.questions)
                        else None
                    )
                    y0, y1, amb = svc.locate_question_vertical_band(page, stem, next_stem)
                    regions = svc.detect_visual_regions(page, y_min=y0, y_max=y1, ambiguous=amb)
                    for order, reg in enumerate(regions, 1):
                        rendered.append(
                            svc.render_region_to_png(
                                page,
                                reg,
                                question_id=qid,
                                raw_file_id=target.raw_file_id,
                                source_page_number=target.source_page_number,
                                display_order=order,
                            )
                        )
            finally:
                doc.close()

            summary = svc.persist_assets(
                db,
                rendered,
                primary_source_id=target.primary_source_id,
                dry_run=dry_run,
            )
            total_regions += summary.regions_detected
            total_uploaded += summary.uploaded
            total_skipped += summary.skipped_idempotent
            total_db_created += summary.db_created
            failures.extend(summary.failed)
            logger.info(
                "Pilot page %d/%d (%s p.%d): questions=%d, regions=%d, uploaded=%d, db_created=%d",
                idx,
                len(targets),
                target.s3_key,
                target.source_page_number,
                len(target.questions),
                summary.regions_detected,
                summary.uploaded,
                summary.db_created,
            )

    return {
        "dry_run": dry_run,
        "pages_selected": len(targets),
        "regions_detected": total_regions,
        "uploaded": total_uploaded,
        "skipped_idempotent": total_skipped,
        "db_created": total_db_created,
        "failures": failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run 5-page diagram extraction pilot.")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Perform actual S3 uploads and DB persistence (default is dry-run).",
    )
    args = parser.parse_args(argv)
    setup_logging("INFO")
    with get_session_factory()() as db:
        res = run_pilot(db, dry_run=not args.execute, limit=5)
        print("PILOT_SUMMARY:", res)
        return 0 if not res["failures"] else 1


if __name__ == "__main__":
    sys.exit(main())
