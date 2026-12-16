"""Safe, resumable re-ingestion service for missing JEE Main source PDFs in S3."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import time
from typing import Any
import uuid

from botocore.exceptions import ClientError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.storage import StoredFile
from app.storage.s3 import get_s3_client

logger = get_logger(__name__)


@dataclass(frozen=True)
class PreflightItem:
    """Validated 1:1 mapping between a stored_files row and its local PDF."""

    file_id: uuid.UUID
    s3_bucket: str
    s3_key: str
    original_filename: str
    local_path: Path
    file_size_bytes: int
    sha256_checksum: str
    question_count: int


@dataclass
class PreflightReport:
    """Result of Phase 1 preflight validation."""

    total_db_records: int = 0
    matched_count: int = 0
    missing_local: list[str] = field(default_factory=list)
    ambiguous_local: list[str] = field(default_factory=list)
    empty_or_unreadable: list[str] = field(default_factory=list)
    items: list[PreflightItem] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return (
            self.total_db_records > 0
            and self.matched_count == self.total_db_records
            and not self.missing_local
            and not self.ambiguous_local
            and not self.empty_or_unreadable
        )


@dataclass
class RecoverySummary:
    """Summary of Phase 2–4 execution."""

    dry_run: bool = True
    total_items: int = 0
    uploaded: int = 0
    skipped_verified: int = 0
    checksum_mismatches: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    db_updated: int = 0
    post_verified: int = 0


def compute_sha256_and_size(path: Path) -> tuple[str, int]:
    """Compute SHA-256 hex digest and byte size of a local file."""
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


class PDFRecoveryService:
    """Orchestrates preflight, resumable S3 upload, DB metadata update, and verification."""

    def __init__(
        self,
        sample_data_dir: Path | None = None,
        fallback_dir: Path | None = None,
        s3_boto_client: Any | None = None,
        max_retries: int = 2,
    ) -> None:
        backend_dir = Path(__file__).resolve().parents[2]
        self.sample_data_dir = sample_data_dir or (backend_dir / "sample_data")
        self.fallback_dir = fallback_dir if fallback_dir is not None else (backend_dir if sample_data_dir is None else None)
        self._s3 = s3_boto_client
        self.max_retries = max_retries

    @property
    def s3(self) -> Any:
        if self._s3 is None:
            self._s3 = get_s3_client()._client
        return self._s3

    def run_preflight(self, db: Session) -> PreflightReport:
        """Phase 1: Match all referenced stored_files rows to unique local PDFs."""
        rows = db.execute(
            text(
                """
                SELECT sf.file_id, sf.s3_bucket, sf.s3_key, sf.original_filename,
                       count(q.question_id) AS q_cnt
                FROM exam_data.questions q
                JOIN archive_storage.stored_files sf ON q.raw_file_id = sf.file_id
                GROUP BY 1, 2, 3, 4
                ORDER BY sf.original_filename
                """
            )
        ).fetchall()

        local_index: dict[str, list[Path]] = {}
        if self.sample_data_dir.exists():
            for p in self.sample_data_dir.rglob("*.pdf"):
                local_index.setdefault(p.name.lower(), []).append(p)

        fallback_index: dict[str, list[Path]] = {}
        if self.fallback_dir and self.fallback_dir.exists():
            for p in self.fallback_dir.glob("*.pdf"):
                fallback_index.setdefault(p.name.lower(), []).append(p)

        report = PreflightReport(total_db_records=len(rows))
        for r in rows:
            fn = (r.original_filename or "").strip()
            matches = local_index.get(fn.lower(), [])
            if not matches and fallback_index:
                matches = fallback_index.get(fn.lower(), [])
            if not matches:
                report.missing_local.append(fn)
                continue
            if len(matches) > 1:
                report.ambiguous_local.append(f"{fn} ({len(matches)} matches)")
                continue

            local_path = matches[0]
            try:
                sha256_hex, size_bytes = compute_sha256_and_size(local_path)
            except OSError as exc:
                report.empty_or_unreadable.append(f"{fn}: {exc}")
                continue

            if size_bytes <= 0:
                report.empty_or_unreadable.append(f"{fn}: 0 bytes")
                continue

            report.items.append(
                PreflightItem(
                    file_id=r.file_id,
                    s3_bucket=r.s3_bucket,
                    s3_key=r.s3_key,
                    original_filename=fn,
                    local_path=local_path,
                    file_size_bytes=size_bytes,
                    sha256_checksum=sha256_hex,
                    question_count=int(r.q_cnt),
                )
            )
            report.matched_count += 1

        return report

    def _head_object_safe(self, bucket: str, key: str) -> dict[str, Any] | None:
        try:
            return self.s3.head_object(Bucket=bucket, Key=key)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise

    def restore_pdfs(
        self,
        db: Session,
        preflight: PreflightReport,
        *,
        dry_run: bool = True,
    ) -> RecoverySummary:
        """Phase 2 & 3: Upload verified PDFs to S3 and update stored_files metadata."""
        if not preflight.is_valid:
            raise ValueError("Preflight validation failed; aborting recovery.")

        summary = RecoverySummary(dry_run=dry_run, total_items=len(preflight.items))
        if dry_run:
            logger.info("Dry-run mode: %d PDFs validated and ready for upload.", len(preflight.items))
            return summary

        for item in preflight.items:
            try:
                existing = self._head_object_safe(item.s3_bucket, item.s3_key)
                if existing is not None:
                    remote_len = int(existing.get("ContentLength", -1))
                    remote_sha = (existing.get("Metadata") or {}).get("sha256")
                    if remote_len == item.file_size_bytes and remote_sha == item.sha256_checksum:
                        summary.skipped_verified += 1
                        self._update_db_record(db, item)
                        summary.db_updated += 1
                        continue
                    # Never silently overwrite an existing S3 object with a mismatch
                    msg = (
                        f"{item.s3_key}: existing S3 object mismatch "
                        f"(remote_len={remote_len}, local_len={item.file_size_bytes}, remote_sha={remote_sha})"
                    )
                    logger.warning(msg)
                    summary.checksum_mismatches.append(msg)
                    continue

                # Upload with transient retry
                self._upload_with_retry(item)

                # Verify remote ContentLength and SHA-256 metadata
                verified = self._head_object_safe(item.s3_bucket, item.s3_key)
                if verified is None:
                    raise RuntimeError(f"Post-upload head_object returned 404 for {item.s3_key}")
                remote_len = int(verified.get("ContentLength", -1))
                remote_sha = (verified.get("Metadata") or {}).get("sha256")
                if remote_len != item.file_size_bytes or remote_sha != item.sha256_checksum:
                    raise RuntimeError(
                        f"Post-upload verification mismatch for {item.s3_key}: "
                        f"len={remote_len}/{item.file_size_bytes}, sha={remote_sha}/{item.sha256_checksum}"
                    )

                summary.uploaded += 1
                self._update_db_record(db, item)
                summary.db_updated += 1
                logger.info("Restored and verified %s (%d bytes)", item.s3_key, item.file_size_bytes)

            except Exception as exc:
                logger.error("Failed to restore %s: %s", item.s3_key, exc)
                summary.failed.append(f"{item.s3_key}: {exc}")

        return summary

    def _upload_with_retry(self, item: PreflightItem) -> None:
        body = item.local_path.read_bytes()
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 2):
            try:
                self.s3.put_object(
                    Bucket=item.s3_bucket,
                    Key=item.s3_key,
                    Body=body,
                    ContentType="application/pdf",
                    Metadata={"sha256": item.sha256_checksum},
                )
                return
            except Exception as exc:
                last_exc = exc
                if attempt <= self.max_retries:
                    time.sleep(0.2 * attempt)
        assert last_exc is not None
        raise last_exc

    @staticmethod
    def _update_db_record(db: Session, item: PreflightItem) -> None:
        sf = db.get(StoredFile, item.file_id)
        if sf is None:
            raise RuntimeError(f"StoredFile {item.file_id} not found in database.")
        sf.file_size_bytes = item.file_size_bytes
        sf.sha256_checksum = item.sha256_checksum
        db.commit()
