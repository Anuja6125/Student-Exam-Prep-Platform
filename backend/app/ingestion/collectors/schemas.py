"""Standardized generic extraction schemas for Website, ZIP, and YouTube collectors."""

from typing import Any, Literal

from pydantic import BaseModel, Field

CollectorStatus = Literal["success", "partial", "empty", "invalid", "error"]
CollectorSourceType = Literal["website", "zip_archive", "youtube_transcript"]


class CollectorProvenance(BaseModel):
    """Provenance metadata for any collected resource."""

    collector_name: str
    collector_version: str = "unknown"
    source_locator: str  # Sanitized URL, video ID, or basename (never full local path)


class CrawledPage(BaseModel):
    """Single deterministically crawled webpage."""

    url: str
    title: str | None = None
    markdown: str = ""
    text: str = ""
    headings: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    depth: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class WebsiteCollectionResult(BaseModel):
    """Standardized output returned by WebsiteCollector (Crawl4AI)."""

    source_type: Literal["website"] = "website"
    original_url: str
    allowed_domains: list[str] = Field(default_factory=list)
    pages: list[CrawledPage] = Field(default_factory=list)
    page_count: int = 0
    status: CollectorStatus
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    provenance: CollectorProvenance


class ExtractedZipEntry(BaseModel):
    """Metadata and optional in-memory bytes reference for a validated ZIP entry."""

    archive_path: str
    original_filename: str
    detected_file_type: str | None = None
    mime_type: str | None = None
    confidence: float | None = None
    size_bytes: int = 0
    is_supported: bool = False
    is_duplicate_filename: bool = False
    nesting_depth: int = 0
    # In-memory bytes held for downstream Docling/PaddleOCR parsers; excluded from JSON serialization
    content_bytes: bytes | None = Field(default=None, exclude=True)


class ZipCollectionResult(BaseModel):
    """Standardized output returned by ZipCollector (built-in zipfile + Magika)."""

    source_type: Literal["zip_archive"] = "zip_archive"
    original_filename: str
    total_entries: int = 0
    extracted_entries: list[ExtractedZipEntry] = Field(default_factory=list)
    skipped_entries: list[str] = Field(default_factory=list)
    duplicate_filenames: list[str] = Field(default_factory=list)
    total_extracted_bytes: int = 0
    status: CollectorStatus
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    provenance: CollectorProvenance


class TranscriptSegment(BaseModel):
    """Timestamped YouTube caption segment."""

    text: str
    start_seconds: float
    duration_seconds: float


class YouTubeCollectionResult(BaseModel):
    """Standardized output returned by YouTubeTranscriptCollector."""

    source_type: Literal["youtube_transcript"] = "youtube_transcript"
    original_source: str
    video_id: str | None = None
    video_title: str | None = None
    language: str | None = None
    language_code: str | None = None
    is_generated: bool | None = None
    full_transcript: str = ""
    segments: list[TranscriptSegment] = Field(default_factory=list)
    status: CollectorStatus
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    provenance: CollectorProvenance
