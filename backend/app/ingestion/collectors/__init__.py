"""Independent data collectors package (Website, ZIP, YouTube)."""

from app.ingestion.collectors.schemas import (
    CollectorProvenance,
    CrawledPage,
    ExtractedZipEntry,
    TranscriptSegment,
    WebsiteCollectionResult,
    YouTubeCollectionResult,
    ZipCollectionResult,
)
from app.ingestion.collectors.website_collector import WebsiteCollector
from app.ingestion.collectors.youtube_collector import (
    YouTubeTranscriptCollector,
    extract_youtube_video_id,
)
from app.ingestion.collectors.zip_collector import ZipCollector

__all__ = [
    "CollectorProvenance",
    "CrawledPage",
    "ExtractedZipEntry",
    "TranscriptSegment",
    "WebsiteCollectionResult",
    "WebsiteCollector",
    "YouTubeCollectionResult",
    "YouTubeTranscriptCollector",
    "ZipCollectionResult",
    "ZipCollector",
    "extract_youtube_video_id",
]
