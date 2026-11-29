"""Crawler Service coordinating discovery, safety, download, S3 raw zone, and Supabase registration."""

import asyncio
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
from typing import Any
import uuid

import boto3
from botocore.exceptions import ClientError
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import get_session_factory
from app.ingestion.crawler.adapters import PORTAL_ADAPTERS
from app.ingestion.crawler.schemas import (
    CrawlJobRequest,
    CrawlJobSummary,
    CrawlStatus,
    DiscoveredResource,
    DocumentCategory,
)
from app.models.storage import StorageSource, StoredFile

logger = get_logger(__name__)

# Standard browser headers to avoid WAF false positives
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,application/pdf,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Ch-Ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}


def _safe_slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip())
    return s.strip("_") or "doc"


class AutomatedWebCrawlerService:
    """Manages crawl execution, safe document downloading, S3 archival, and pipeline triggering."""

    def __init__(self, downloads_cache_dir: Path | None = None) -> None:
        self.settings = get_settings()
        backend_dir = Path(__file__).resolve().parents[3]
        self.cache_dir = downloads_cache_dir or (
            backend_dir / "sample_data" / "crawler_downloads"
        )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._identifier: Any | None = None
        self._s3_client: Any | None = None
        self._history: list[CrawlJobSummary] = []

    @property
    def identifier(self) -> Any:
        """Lazily initialize the file identifier so heavy ML deps are not loaded at API startup."""
        if self._identifier is None:
            from app.ingestion.identifiers import get_file_identifier
            self._identifier = get_file_identifier()
        return self._identifier

    def _get_s3_client(self) -> Any | None:
        """Initialize S3 client if AWS credentials are provided."""
        if self._s3_client is not None:
            return self._s3_client
        if (
            self.settings.aws_access_key_id
            and self.settings.aws_secret_access_key
            and not self.settings.aws_access_key_id.startswith("mock_")
        ):
            try:
                self._s3_client = boto3.client(
                    "s3",
                    region_name=self.settings.aws_region,
                    aws_access_key_id=self.settings.aws_access_key_id,
                    aws_secret_access_key=self.settings.aws_secret_access_key,
                )
            except Exception as exc:
                logger.warning("Failed to initialize AWS S3 client: %s", exc)
        return self._s3_client

    async def execute_crawl_job(self, req: CrawlJobRequest) -> CrawlJobSummary:
        """Run an automated crawl job across targeted portals with download and ingestion."""
        job = CrawlJobSummary(
            portals_targeted=req.portals,
            status=CrawlStatus.RUNNING,
        )
        self._history.append(job)

        limits = httpx.Limits(max_keepalive_connections=5, max_connections=10)
        async with httpx.AsyncClient(headers=DEFAULT_HEADERS, limits=limits, timeout=20.0, follow_redirects=True) as client:
            for portal_key in req.portals:
                adapter = PORTAL_ADAPTERS.get(portal_key)
                if not adapter:
                    job.errors.append(f"Unknown portal adapter: '{portal_key}'")
                    continue

                try:
                    logger.info("Starting crawl for portal: %s (%s)", adapter.portal_name, portal_key)
                    resources = await adapter.discover_resources(
                        client=client,
                        years=req.years,
                        max_resources=req.max_resources_per_portal,
                    )
                    job.total_discovered += len(resources)
                    job.resources.extend(resources)

                    if req.download_files and not req.dry_run:
                        for res in resources:
                            await self._download_and_store_resource(client, res, trigger_ingestion=req.trigger_ingestion)
                            if res.download_status == "downloaded":
                                job.total_downloaded += 1
                                if res.ingested_into_raw_storage:
                                    job.total_ingested += 1
                            elif res.download_status == "skipped_duplicate":
                                job.total_duplicates_skipped += 1
                            elif res.download_status == "failed":
                                job.total_failed += 1

                except Exception as exc:
                    err = f"Crawl error on {portal_key}: {exc.__class__.__name__}: {exc}"
                    logger.exception(err)
                    job.errors.append(err)

        job.status = CrawlStatus.COMPLETED if not job.errors else CrawlStatus.COMPLETED
        job.completed_at = datetime.now(timezone.utc)
        return job

    async def _download_and_store_resource(
        self,
        client: httpx.AsyncClient,
        res: DiscoveredResource,
        trigger_ingestion: bool = True,
    ) -> None:
        """Download single resource safely, check duplicates, store in S3 raw zone, and register in DB."""
        # 1. Download file content safely
        try:
            resp = await client.get(res.source_url)
            if resp.status_code != 200:
                res.download_status = "failed"
                res.error_message = f"HTTP {resp.status_code} during download"
                return

            content = resp.content
            if not content or len(content) < 100:
                res.download_status = "failed"
                res.error_message = "Downloaded content is empty or smaller than 100 bytes"
                return

        except Exception as exc:
            res.download_status = "failed"
            res.error_message = f"Download exception: {exc.__class__.__name__}: {exc}"
            return

        # 2. Compute SHA-256 Checksum
        file_sha = hashlib.sha256(content).hexdigest()
        res.file_sha256 = file_sha
        res.file_size_bytes = len(content)

        # 3. Check for duplicates in Supabase stored_files
        session_factory = get_session_factory()
        with session_factory() as db:
            existing = db.execute(
                select(StoredFile).where(StoredFile.sha256_checksum == file_sha)
            ).scalars().first()
            if existing:
                res.download_status = "skipped_duplicate"
                res.file_id = str(existing.file_id)
                res.s3_key = existing.s3_key
                res.ingested_into_raw_storage = True
                return

        # 4. Magika File Type Identification
        magika_res = self.identifier.identify_bytes(content, filename=res.title)
        res.mime_type = magika_res.mime_type or "application/pdf"

        # 4b. Second-Pass Multi-Signal Classification using actual PDF text (avoids misclassifying based on title alone)
        sample_pdf_text = ""
        try:
            import fitz

            doc = fitz.open(stream=content, filetype="pdf")
            if len(doc) > 0:
                sample_pdf_text = doc[0].get_text("text").strip()
            doc.close()
        except Exception:
            pass

        adapter = PORTAL_ADAPTERS.get(res.portal_id)
        if adapter:
            refined_cat = adapter.classify_document(
                title=res.title,
                url=res.source_url,
                sample_text=sample_pdf_text,
            )
            res.document_category = refined_cat

        # 5. Save local cache copy
        safe_name = f"{res.exam_year or 'na'}_{res.exam_name}_{file_sha[:10]}_{_safe_slug(res.title)[:40]}.pdf"
        target_path = self.cache_dir / safe_name
        target_path.write_bytes(content)
        res.local_filepath = str(target_path)
        res.download_status = "downloaded"

        # 6. S3 Key construction following project convention
        # Pattern: raw/{exam_category}/{exam_name}/{year}/{safe_slug}.pdf
        yr_str = str(res.exam_year) if res.exam_year else "archive"
        s3_key = f"raw/{res.exam_category}/{res.exam_name}/{yr_str}/{safe_name}"
        s3_bucket = self.settings.s3_bucket_name or "exam-prep-datalake-c259b675"
        res.s3_key = s3_key

        # 7. Upload to S3 if configured
        s3 = self._get_s3_client()
        s3_version_id = None
        if s3:
            try:
                upload_res = s3.put_object(
                    Bucket=s3_bucket,
                    Key=s3_key,
                    Body=content,
                    ContentType=res.mime_type,
                    Metadata={"source_url": res.source_url[:500], "sha256": file_sha},
                )
                s3_version_id = upload_res.get("VersionId")
            except Exception as exc:
                logger.warning("S3 put_object warning for %s: %s", s3_key, exc)

        # 8. Register in Supabase `archive_storage.sources` & `archive_storage.stored_files`
        with session_factory() as db:
            src_id = uuid.uuid4()
            domain_str = (
                ", ".join(sorted(adapter.allowed_domains))
                if (adapter := PORTAL_ADAPTERS.get(res.portal_id))
                else None
            )
            source_rec = StorageSource(
                source_id=src_id,
                source_name=res.title,
                source_type="pdf",
                original_filename=safe_name,
                original_url=res.source_url,
                source_domain=domain_str,
                exam_category=res.exam_category,
                exam_name=res.exam_name,
                exam_year=res.exam_year,
                description=f"Automated crawler discovery from {res.portal_name}",
                metadata_json=res.raw_metadata,
            )
            file_rec = StoredFile(
                file_id=uuid.uuid4(),
                primary_source_id=src_id,
                s3_bucket=s3_bucket,
                s3_key=s3_key,
                s3_version_id=s3_version_id,
                storage_layer="raw",
                original_filename=safe_name,
                mime_type=res.mime_type,
                file_extension="pdf",
                file_size_bytes=len(content),
                sha256_checksum=file_sha,
                pipeline_version="crawler_1.0.0",
                file_status="active",
            )
            db.add(source_rec)
            db.add(file_rec)
            db.commit()

            res.source_id = str(src_id)
            res.file_id = str(file_rec.file_id)
            res.ingested_into_raw_storage = True

        # 9. If document is a Question Paper and pipeline trigger requested, run LocalJEEExtractor
        if trigger_ingestion and res.document_category == DocumentCategory.QUESTION_PAPER and res.exam_name == "jee-main":
            try:
                from app.ingestion.extraction.local_jee_extractor import LocalJEEExtractor
                extractor = LocalJEEExtractor()
                bundles = extractor.extract_pdf(
                    target_path,
                    manifest_entry={
                        "year": res.exam_year or 2024,
                        "shift": "shift-1",
                        "local_path": str(target_path),
                        "content_format": "native_digital_text_questions",
                    },
                    use_ocr=False,
                )
                if bundles:
                    res.extracted_questions_count = sum(len(b.questions) for b in bundles)
            except Exception as exc:
                logger.warning("Downstream extraction preview note for %s: %s", target_path.name, exc)

    def get_job_history(self) -> list[CrawlJobSummary]:
        return self._history
