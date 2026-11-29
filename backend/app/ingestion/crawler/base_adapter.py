"""Abstract base adapter for examination portals."""

from abc import ABC, abstractmethod
import re
from typing import Any
from urllib.parse import urljoin, urlparse

from app.core.logging import get_logger
from app.ingestion.crawler.schemas import DiscoveredResource, DocumentCategory

logger = get_logger(__name__)


class BasePortalAdapter(ABC):
    """Base class for domain-specific official exam portal crawlers."""

    portal_id: str
    portal_name: str
    allowed_domains: set[str]
    default_exam_category: str
    default_exam_name: str

    def is_allowed_url(self, url: str) -> bool:
        """Verify URL domain is strictly in allowed_domains."""
        try:
            host = (urlparse(url).hostname or "").lower()
            return any(host == d or host.endswith(f".{d}") for d in self.allowed_domains)
        except Exception:
            return False

    @abstractmethod
    async def discover_resources(
        self,
        client: Any,
        years: list[int] | None = None,
        max_resources: int = 15,
    ) -> list[DiscoveredResource]:
        """Discover links, classify document types, and return structured metadata."""
        pass

    def classify_document(
        self,
        title: str,
        url: str,
        sample_text: str | None = None,
    ) -> DocumentCategory:
        """Heuristic multi-signal classification using title, URL path, anchor text, and PDF content."""
        clean_title = (title or "").strip()
        url_lower = (url or "").lower()
        combined = f"{clean_title} {url_lower}".lower()
        text_snip = (sample_text or "").lower()[:1500]

        # 1. Check for portal index / directory page first
        if (
            url_lower.endswith("/downloads")
            or url_lower.endswith("/downloads/")
            or "downloads.pdf" in url_lower
            or clean_title.lower() == "downloads"
            or "skip to main content" in text_snip
            or "toggle navigation" in text_snip
        ):
            return DocumentCategory.PORTAL_INDEX

        # 2. Answer Keys (Final vs Provisional vs General)
        if (
            re.search(r"final\s+answer\s*key|final\s*key", combined)
            or re.search(r"final\s+answer\s*key", text_snip)
        ):
            return DocumentCategory.FINAL_ANSWER_KEY

        if (
            re.search(r"provisional\s+answer\s*key|recorded\s+response|tentative\s+answer\s*key|challenge\s+of\s+answer\s*key", combined)
            or re.search(r"provisional\s+answer\s*key|recorded\s+response", text_snip)
        ):
            return DocumentCategory.PROVISIONAL_ANSWER_KEY

        if (
            re.search(r"\banswer\s*keys?\b", combined)
            or re.search(r"\banswer\s*keys?\b", text_snip)
        ):
            return DocumentCategory.ANSWER_KEY

        # 3. Question Papers (check title, URL patterns, or presence of 'Question Paper Name' / 'Duration' / 'Marks')
        if (
            re.search(r"\b(?:b\s*tech|b\s*e|paper\s*[-_\s]*1|shift\s*[-_\s]*[12])\b", combined)
            and re.search(r"\b(?:apr|jan|feb|mar|shift|\d{4})\b", combined)
        ) or re.search(r"question\s*paper|test\s*paper|previous\s*paper", combined):
            return DocumentCategory.QUESTION_PAPER

        if (
            "question paper name :" in text_snip
            or "joint entrance examination" in text_snip and "total marks :" in text_snip
        ):
            return DocumentCategory.QUESTION_PAPER

        # 4. Syllabus / Curriculum
        if re.search(r"\bsyllabus\b|\bcurriculum\b", combined) or "syllabus for" in text_snip:
            return DocumentCategory.SYLLABUS

        # 5. Administrative Notices & Notifications
        if re.search(r"corrigendum|procedure\s+for|advisory|clarification|inviting\s+online|correction\s+in", combined):
            return DocumentCategory.PUBLIC_NOTICE

        if re.search(r"\bnotice\b|public\s*notice|press\s*release", combined) or "public notice" in text_snip:
            return DocumentCategory.PUBLIC_NOTICE

        if re.search(r"notification|information\s*bulletin|admit\s*card|calendar|schedule|faq", combined) or "information bulletin" in text_snip:
            return DocumentCategory.EXAM_NOTIFICATION

        return DocumentCategory.OTHER

    def infer_year(self, text: str) -> int | None:
        """Extract 4-digit exam year (2015-2027) from text or URL."""
        matches = re.findall(r"(?:^|[^\d])(20[12]\d)(?:[^\d]|$)", text)
        if matches:
            # Prefer the most recent year if multiple
            return int(matches[-1])
        return None
