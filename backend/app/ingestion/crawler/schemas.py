"""Pydantic schemas and dataclasses for the automated web crawling module."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field, HttpUrl


class DocumentCategory(str, Enum):
    QUESTION_PAPER = "question_paper"
    SAMPLE_QUESTION_PAPER = "sample_question_paper"
    ANSWER_KEY = "answer_key"
    PROVISIONAL_ANSWER_KEY = "provisional_answer_key"
    FINAL_ANSWER_KEY = "final_answer_key"
    MARKING_SCHEME = "marking_scheme"
    SYLLABUS = "syllabus"
    EXAM_NOTIFICATION = "exam_notification"
    PUBLIC_NOTICE = "public_notice"
    PORTAL_INDEX = "portal_index"
    OTHER = "other"


class CrawlStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class DiscoveredResource(BaseModel):
    """Represents a discovered document link before or after download."""

    resource_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    portal_id: str
    portal_name: str
    source_url: str
    title: str
    document_category: DocumentCategory = DocumentCategory.OTHER
    exam_category: str = "college_entrance"  # college_entrance, central_govt, school_board, state_govt
    exam_name: str                           # jee-main, neet-ug, upsc-cse, upsc-crt, cbse-12, cbse-10
    exam_year: int | None = None
    subject: str | None = None
    shift_or_session: str | None = None
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
    
    # Download state
    download_status: Literal["pending", "downloaded", "skipped_duplicate", "failed"] = "pending"
    local_filepath: str | None = None
    file_sha256: str | None = None
    file_size_bytes: int | None = None
    mime_type: str | None = None
    error_message: str | None = None
    
    # Ingestion tracking
    ingested_into_raw_storage: bool = False
    s3_key: str | None = None
    source_id: str | None = None
    file_id: str | None = None
    extracted_questions_count: int | None = None


class CrawlJobRequest(BaseModel):
    """Request payload to trigger a crawl job."""

    portals: list[str] = Field(default_factory=lambda: ["nta_jee"])
    years: list[int] | None = None
    max_resources_per_portal: int = Field(default=10, ge=1, le=100)
    download_files: bool = True
    trigger_ingestion: bool = True
    dry_run: bool = False


class CrawlJobSummary(BaseModel):
    """Summary of a crawl execution job."""

    job_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    status: CrawlStatus = CrawlStatus.PENDING
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None
    total_discovered: int = 0
    total_downloaded: int = 0
    total_duplicates_skipped: int = 0
    total_failed: int = 0
    total_ingested: int = 0
    resources: list[DiscoveredResource] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
