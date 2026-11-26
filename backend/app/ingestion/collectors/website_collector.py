"""Deterministic Website Collector powered by Crawl4AI (no LLM extraction)."""

import asyncio
from collections import deque
from importlib.metadata import PackageNotFoundError, version as pkg_version
import re
from typing import Any
from urllib.parse import urljoin, urlparse

from app.core.logging import get_logger
from app.ingestion.collectors.schemas import (
    CollectorProvenance,
    CrawledPage,
    WebsiteCollectionResult,
)

logger = get_logger(__name__)

_HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE)


def _get_crawl4ai_version() -> str:
    try:
        return pkg_version("crawl4ai")
    except PackageNotFoundError:
        return "unknown"


def _is_valid_http_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
    except Exception:
        return False


def _domain_matches(url: str, allowed_domains: set[str]) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith(f".{d}") for d in allowed_domains)


class WebsiteCollector:
    """Fetches static and JS-rendered webpages deterministically using Crawl4AI."""

    def __init__(
        self,
        max_depth: int = 0,
        max_pages: int = 5,
        allowed_domains: list[str] | None = None,
    ) -> None:
        self.max_depth = max(0, max_depth)
        self.max_pages = max(1, max_pages)
        self.configured_allowed_domains = (
            [d.lower().strip() for d in allowed_domains if d.strip()]
            if allowed_domains
            else None
        )
        self.collector_version = _get_crawl4ai_version()

    async def _fetch_single_page(self, crawler: Any, url: str) -> Any:
        return await crawler.arun(url=url)

    async def collect(
        self,
        url: str,
        allowed_domains: list[str] | None = None,
        max_depth: int | None = None,
        max_pages: int | None = None,
        crawler: Any | None = None,
    ) -> WebsiteCollectionResult:
        """Deterministically crawl a URL within permitted domains and depth/page limits."""
        clean_url = (url or "").strip()
        provenance = CollectorProvenance(
            collector_name="crawl4ai_website_collector",
            collector_version=self.collector_version,
            source_locator=clean_url or "invalid-url",
        )

        if not _is_valid_http_url(clean_url):
            return WebsiteCollectionResult(
                original_url=clean_url,
                status="invalid",
                errors=["Invalid URL: must include http:// or https:// and a valid hostname."],
                provenance=provenance,
            )

        seed_host = (urlparse(clean_url).hostname or "").lower()
        effective_domains = set(
            [d.lower().strip() for d in allowed_domains if d.strip()]
            if allowed_domains is not None
            else (self.configured_allowed_domains or [seed_host])
        )

        if not _domain_matches(clean_url, effective_domains):
            return WebsiteCollectionResult(
                original_url=clean_url,
                allowed_domains=sorted(effective_domains),
                status="invalid",
                errors=[
                    f"Domain '{seed_host}' is outside permitted domains: {sorted(effective_domains)}."
                ],
                provenance=provenance,
            )

        depth_limit = self.max_depth if max_depth is None else max(0, max_depth)
        page_limit = self.max_pages if max_pages is None else max(1, max_pages)

        pages: list[CrawledPage] = []
        warnings: list[str] = []
        errors: list[str] = []
        visited: set[str] = set()
        queue: deque[tuple[str, int]] = deque([(clean_url, 0)])

        owns_crawler = crawler is None
        if owns_crawler:
            from crawl4ai import AsyncWebCrawler

            crawler_ctx = AsyncWebCrawler()
            active_crawler = await crawler_ctx.__aenter__()
        else:
            crawler_ctx = None
            active_crawler = crawler

        try:
            while queue and len(pages) < page_limit:
                current_url, current_depth = queue.popleft()
                if current_url in visited:
                    continue
                visited.add(current_url)

                try:
                    result = await self._fetch_single_page(active_crawler, current_url)
                except Exception as exc:
                    errors.append(f"Failed to fetch '{current_url}': {exc.__class__.__name__}")
                    continue

                if not getattr(result, "success", False):
                    err_msg = getattr(result, "error_message", None) or "Crawl failed."
                    errors.append(f"Unreachable or failed URL '{current_url}': {err_msg}")
                    continue

                raw_md = getattr(result, "markdown", "") or ""
                if not isinstance(raw_md, str):
                    raw_md = getattr(raw_md, "raw_markdown", "") or str(raw_md)

                metadata = getattr(result, "metadata", None) or {}
                title = metadata.get("title") if isinstance(metadata, dict) else None
                headings = [m.strip() for m in _HEADING_RE.findall(raw_md)]

                # Collect internal/permitted links
                raw_links = getattr(result, "links", None) or {}
                discovered_links: list[str] = []
                if isinstance(raw_links, dict):
                    for bucket in ("internal", "external"):
                        for link_obj in raw_links.get(bucket, []) or []:
                            href = link_obj.get("href") if isinstance(link_obj, dict) else str(link_obj)
                            if not href:
                                continue
                            abs_url = urljoin(current_url, href)
                            if _is_valid_http_url(abs_url) and _domain_matches(abs_url, effective_domains):
                                discovered_links.append(abs_url)
                                if current_depth < depth_limit and abs_url not in visited:
                                    queue.append((abs_url, current_depth + 1))

                pages.append(
                    CrawledPage(
                        url=current_url,
                        title=title,
                        markdown=raw_md.strip(),
                        text=re.sub(r"[#*_`>\[\]]+", "", raw_md).strip(),
                        headings=headings,
                        links=sorted(set(discovered_links)),
                        depth=current_depth,
                        metadata=metadata if isinstance(metadata, dict) else {},
                    )
                )
        finally:
            if owns_crawler and crawler_ctx is not None:
                await crawler_ctx.__aexit__(None, None, None)

        if not pages:
            status = "error" if errors else "empty"
        elif errors:
            status = "partial"
        else:
            status = "success"

        return WebsiteCollectionResult(
            original_url=clean_url,
            allowed_domains=sorted(effective_domains),
            pages=pages,
            page_count=len(pages),
            status=status,
            warnings=warnings,
            errors=errors,
            provenance=provenance,
        )

    def collect_sync(self, url: str, **kwargs: Any) -> WebsiteCollectionResult:
        """Synchronous convenience wrapper around collect()."""
        return asyncio.run(self.collect(url, **kwargs))
