"""Automated Web Crawler package."""

from app.ingestion.crawler.base_adapter import BasePortalAdapter
from app.ingestion.crawler.crawler_service import AutomatedWebCrawlerService
from app.ingestion.crawler.schemas import (
    CrawlJobRequest,
    CrawlJobSummary,
    CrawlStatus,
    DiscoveredResource,
    DocumentCategory,
)

__all__ = [
    "AutomatedWebCrawlerService",
    "BasePortalAdapter",
    "CrawlJobRequest",
    "CrawlJobSummary",
    "CrawlStatus",
    "DiscoveredResource",
    "DocumentCategory",
]
