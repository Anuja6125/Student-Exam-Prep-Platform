"""NTA (National Testing Agency) Portal Adapter for JEE Main & NEET."""

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
import httpx

from app.core.logging import get_logger
from app.ingestion.crawler.base_adapter import BasePortalAdapter
from app.ingestion.crawler.schemas import DiscoveredResource, DocumentCategory

logger = get_logger(__name__)


class NTAPortalAdapter(BasePortalAdapter):
    """Discovers official JEE Main and NEET papers, answer keys, and syllabus from NTA."""

    portal_id = "nta_jee"
    portal_name = "National Testing Agency (JEE / NEET)"
    allowed_domains = {
        "nta.ac.in",
        "jeemain.nta.nic.in",
        "jeemain.nta.ac.in",
        "neet.nta.nic.in",
        "ntaexam.net",
        "cdnbbsr.s3waas.gov.in",
        "s3waas.gov.in",
    }
    default_exam_category = "college_entrance"
    default_exam_name = "jee-main"

    CRAWL_TARGETS = [
        # Official NEET Archive with historical Question Papers
        {"url": "https://neet.nta.nic.in/archive/", "exam": "neet-ug", "category": "college_entrance"},
        # Official NEET portal
        {"url": "https://neet.nta.nic.in/", "exam": "neet-ug", "category": "college_entrance"},
        # Official JEE Main portal
        {"url": "https://jeemain.nta.nic.in/", "exam": "jee-main", "category": "college_entrance"},
        # S3WaaS uploads repository index
        {"url": "https://cdnbbsr.s3waas.gov.in/", "exam": "jee-main", "category": "college_entrance"},
        # NTA official main index & archive
        {"url": "https://nta.ac.in/Downloads", "exam": "jee-main", "category": "college_entrance"},
    ]

    async def discover_resources(
        self,
        client: httpx.AsyncClient,
        years: list[int] | None = None,
        max_resources: int = 15,
    ) -> list[DiscoveredResource]:
        discovered: list[DiscoveredResource] = []
        seen_urls: set[str] = set()
        inspected_index_pages: set[str] = set()
        index_queue = [t["url"] for t in self.CRAWL_TARGETS]

        while index_queue and len(discovered) < max_resources:
            target_url = index_queue.pop(0)
            if target_url in inspected_index_pages:
                continue
            inspected_index_pages.add(target_url)

            try:
                resp = await client.get(target_url, timeout=15.0, follow_redirects=True)
                if resp.status_code != 200:
                    logger.warning("NTA target %s returned HTTP %d", target_url, resp.status_code)
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")

                for a_tag in soup.find_all("a", href=True):
                    if len(discovered) >= max_resources:
                        break

                    href = a_tag["href"].strip()
                    if not href or href.startswith("javascript:") or href.startswith("#"):
                        continue

                    full_url = urljoin(target_url, href)
                    if not self.is_allowed_url(full_url) or full_url in seen_urls:
                        continue

                    link_text = re.sub(r"\s+", " ", a_tag.get_text()).strip()
                    title = link_text or a_tag.get("title") or full_url.split("/")[-1]
                    combined_cue = f"{title} {full_url}".lower()

                    # Check if this link is a sub-index/directory page
                    if (
                        any(d in full_url.lower() for d in ["jeemain.nta.nic.in", "neet.nta.nic.in/archive", "downloads"])
                        and not full_url.lower().endswith(".pdf")
                        and full_url not in inspected_index_pages
                        and full_url not in index_queue
                    ):
                        index_queue.append(full_url)
                        continue

                    is_pdf = full_url.lower().endswith(".pdf")
                    has_exam_kw = any(
                        kw in combined_cue
                        for kw in [
                            "paper", "shift", "answer key", "answer keys", "syllabus", 
                            "bulletin", "notice", "corrigendum", "question", "neet qp", "qp"
                        ]
                    )

                    if not is_pdf and not has_exam_kw:
                        continue

                    seen_urls.add(full_url)
                    
                    # Specific check for NEET QP title
                    if "neet qp" in combined_cue or "neet question paper" in combined_cue:
                        doc_cat = DocumentCategory.QUESTION_PAPER
                    else:
                        doc_cat = self.classify_document(title, full_url)

                    # Do NOT treat portal index pages as downloadable question documents
                    if doc_cat == DocumentCategory.PORTAL_INDEX:
                        if full_url not in inspected_index_pages and full_url not in index_queue:
                            index_queue.append(full_url)
                        continue

                    inferred_year = self.infer_year(f"{title} {full_url}")
                    if years and inferred_year and inferred_year not in years:
                        continue

                    # Contextual exam routing (NEET vs JEE)
                    is_neet = "neet" in combined_cue or "neet" in target_url.lower()
                    exam_name = "neet-ug" if is_neet else "jee-main"

                    resource = DiscoveredResource(
                        portal_id=self.portal_id,
                        portal_name=self.portal_name,
                        source_url=full_url,
                        title=title[:255],
                        document_category=doc_cat,
                        exam_category="college_entrance",
                        exam_name=exam_name,
                        exam_year=inferred_year,
                        raw_metadata={
                            "seed_url": target_url,
                            "anchor_text": link_text,
                        },
                    )
                    discovered.append(resource)

            except Exception as exc:
                logger.warning("Error crawling NTA target %s: %s", target_url, exc)

        # Prioritize Question Papers & Answer Keys
        cat_priority = {
            DocumentCategory.QUESTION_PAPER: 0,
            DocumentCategory.FINAL_ANSWER_KEY: 1,
            DocumentCategory.PROVISIONAL_ANSWER_KEY: 2,
            DocumentCategory.ANSWER_KEY: 3,
            DocumentCategory.SYLLABUS: 4,
            DocumentCategory.EXAM_NOTIFICATION: 5,
            DocumentCategory.PUBLIC_NOTICE: 6,
            DocumentCategory.OTHER: 7,
            DocumentCategory.PORTAL_INDEX: 8,
        }
        discovered.sort(key=lambda r: (cat_priority.get(r.document_category, 99), r.title))
        return discovered[:max_resources]
