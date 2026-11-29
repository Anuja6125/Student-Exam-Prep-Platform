"""UPSC, SSC, and CBSE Portal Adapters for Multi-Exam Expansion."""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import httpx

from app.core.logging import get_logger
from app.ingestion.crawler.base_adapter import BasePortalAdapter
from app.ingestion.crawler.schemas import DiscoveredResource, DocumentCategory

logger = get_logger(__name__)


class UPSCPortalAdapter(BasePortalAdapter):
    """Discovers UPSC Question Papers and Official Answer Keys with granular exam taxonomy."""

    portal_id = "upsc_cse"
    portal_name = "Union Public Service Commission (UPSC)"
    allowed_domains = {"upsc.gov.in", "www.upsc.gov.in"}
    default_exam_category = "central_govt"
    default_exam_name = "upsc-crt"  # Default recruitment test code

    CRAWL_TARGETS = [
        "https://www.upsc.gov.in/recruitment-tests/question-papers/",
        "https://www.upsc.gov.in/recruitment-tests/answer-keys/",
        "https://www.upsc.gov.in/examination-calendar/",
    ]

    def _determine_exam_name(self, title: str, url: str) -> str:
        """Distinguish UPSC Civil Services Exam (CSE) from Central Recruitment Tests (CRT)."""
        combined = f"{title} {url}".lower()
        if any(k in combined for k in ["civil services", "cse", "csp", "csm", "prelim"]):
            return "upsc-cse"
        if any(k in combined for k in ["crt", "recruitment test", "gat-dcio", "director", "officer", "inspector"]):
            return "upsc-crt"
        return "upsc-other"

    async def discover_resources(
        self,
        client: httpx.AsyncClient,
        years: list[int] | None = None,
        max_resources: int = 15,
    ) -> list[DiscoveredResource]:
        discovered: list[DiscoveredResource] = []
        seen_urls: set[str] = set()

        for target_url in self.CRAWL_TARGETS:
            if len(discovered) >= max_resources:
                break
            try:
                resp = await client.get(target_url, timeout=15.0, follow_redirects=True)
                if resp.status_code != 200:
                    continue

                html = resp.text
                soup = BeautifulSoup(html, "html.parser")

                # Strategy 1: Look for embedded Next.js JSON document URLs
                doc_matches = re.finditer(
                    r'(?:postName|vacancyNumber|documentTitle|Title)[\"\':\s]+([^\"\}]+).*?'
                    r'documentEnglishUrl[^h]*(https://[^\s\"\\]+\.pdf)',
                    html,
                )
                for m in doc_matches:
                    if len(discovered) >= max_resources:
                        break
                    raw_title, full_url = m.groups()
                    if full_url in seen_urls or not self.is_allowed_url(full_url):
                        continue

                    title = re.sub(r"\\u[0-9a-fA-F]{4}", " ", raw_title).strip()
                    seen_urls.add(full_url)
                    
                    # Determine DocumentCategory
                    if "anskey" in full_url.lower() or "answer" in title.lower():
                        doc_cat = DocumentCategory.FINAL_ANSWER_KEY
                    elif "qp" in full_url.lower() or "question" in title.lower():
                        doc_cat = DocumentCategory.QUESTION_PAPER
                    else:
                        doc_cat = self.classify_document(title, full_url)

                    exam_name = self._determine_exam_name(title, full_url)
                    inferred_yr = self.infer_year(f"{title} {full_url}")
                    if years and inferred_yr and inferred_yr not in years:
                        continue

                    discovered.append(
                        DiscoveredResource(
                            portal_id=self.portal_id,
                            portal_name=self.portal_name,
                            source_url=full_url,
                            title=title[:255] or "UPSC Document",
                            document_category=doc_cat,
                            exam_category=self.default_exam_category,
                            exam_name=exam_name,
                            exam_year=inferred_yr,
                            raw_metadata={
                                "seed_url": target_url, 
                                "source": "next_rsc_payload",
                                "exam_type": "Recruitment Test (CRT)" if exam_name == "upsc-crt" else "Civil Services"
                            },
                        )
                    )

                # Strategy 2: Parse table rows with view-doc-btn buttons
                for tr in soup.find_all("tr"):
                    if len(discovered) >= max_resources:
                        break
                    btn = tr.find("button", class_="view-doc-btn") or tr.find("button")
                    if not btn:
                        continue
                    btn_title = btn.get("title") or btn.get("aria-label", "")
                    tds = tr.find_all("td")
                    row_text = " ".join(td.get_text().strip() for td in tds)

                    pdf_find = re.search(
                        rf'(https://[^\s\"\\]+uploads/[^\s\"\\]*{re.escape(btn_title)}[^\s\"\\]*\.pdf)',
                        html,
                    )
                    if pdf_find:
                        pdf_url = pdf_find.group(1)
                        if pdf_url not in seen_urls and self.is_allowed_url(pdf_url):
                            seen_urls.add(pdf_url)
                            title = btn_title or row_text[:80]
                            if "anskey" in pdf_url.lower() or "answer" in title.lower():
                                doc_cat = DocumentCategory.FINAL_ANSWER_KEY
                            elif "qp" in pdf_url.lower() or "question" in title.lower():
                                doc_cat = DocumentCategory.QUESTION_PAPER
                            else:
                                doc_cat = self.classify_document(title, pdf_url)

                            exam_name = self._determine_exam_name(title, pdf_url)
                            inferred_yr = self.infer_year(f"{title} {pdf_url}")
                            if years and inferred_yr and inferred_yr not in years:
                                continue

                            discovered.append(
                                DiscoveredResource(
                                    portal_id=self.portal_id,
                                    portal_name=self.portal_name,
                                    source_url=pdf_url,
                                    title=title[:255],
                                    document_category=doc_cat,
                                    exam_category=self.default_exam_category,
                                    exam_name=exam_name,
                                    exam_year=inferred_yr,
                                    raw_metadata={
                                        "seed_url": target_url, 
                                        "row_text": row_text[:200],
                                        "exam_type": "Recruitment Test (CRT)" if exam_name == "upsc-crt" else "Civil Services"
                                    },
                                )
                            )
            except Exception as exc:
                logger.warning("UPSC crawl error for %s: %s", target_url, exc)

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


class CBSEPortalAdapter(BasePortalAdapter):
    """Discovers CBSE Class 10 & 12 Sample Papers, Actual Board Papers, and Marking Schemes."""

    portal_id = "cbse_boards"
    portal_name = "Central Board of Secondary Education (CBSE)"
    allowed_domains = {"cbse.gov.in", "www.cbse.gov.in", "cbseacademic.nic.in"}
    default_exam_category = "school_board"
    default_exam_name = "cbse-12"

    CRAWL_TARGETS = [
        "https://cbseacademic.nic.in/sqp_classxii_2023-24.html",
        "https://cbseacademic.nic.in/sqp_classx_2023-24.html",
        "https://www.cbse.gov.in/cbsenew/question-paper.html",
    ]

    async def discover_resources(
        self,
        client: httpx.AsyncClient,
        years: list[int] | None = None,
        max_resources: int = 15,
    ) -> list[DiscoveredResource]:
        discovered: list[DiscoveredResource] = []
        seen_urls: set[str] = set()

        for target_url in self.CRAWL_TARGETS:
            if len(discovered) >= max_resources:
                break
            try:
                resp = await client.get(target_url, timeout=15.0, follow_redirects=True)
                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                is_sqp_portal = "sqp" in target_url.lower()

                # Table row parsing for SQP portals
                for tr in soup.find_all("tr"):
                    if len(discovered) >= max_resources:
                        break
                    tds = tr.find_all("td")
                    if len(tds) >= 2:
                        subj_name = tds[1].get_text().strip() if len(tds) > 2 else tds[0].get_text().strip()
                        for a_tag in tr.find_all("a", href=True):
                            href = a_tag["href"].strip()
                            full_url = urljoin(target_url, href)
                            if not self.is_allowed_url(full_url) or full_url in seen_urls:
                                continue
                            if not full_url.lower().endswith(".pdf"):
                                continue

                            seen_urls.add(full_url)
                            link_label = a_tag.get_text().strip()
                            
                            # Distinguish Sample Papers vs Marking Schemes vs Actual Papers
                            if "ms" in link_label.lower() or "-ms" in full_url.lower():
                                title = f"{subj_name} Marking Scheme (Answer Key)"
                                doc_cat = DocumentCategory.MARKING_SCHEME
                            elif is_sqp_portal or "-sqp" in full_url.lower():
                                title = f"{subj_name} Sample Question Paper (SQP)"
                                doc_cat = DocumentCategory.SAMPLE_QUESTION_PAPER
                            else:
                                title = f"{subj_name} Official Question Paper"
                                doc_cat = DocumentCategory.QUESTION_PAPER

                            exam_name = "cbse-10" if "classx_" in target_url.lower() else "cbse-12"
                            inferred_yr = self.infer_year(f"{target_url} {full_url}") or 2024
                            if years and inferred_yr and inferred_yr not in years:
                                continue

                            discovered.append(
                                DiscoveredResource(
                                    portal_id=self.portal_id,
                                    portal_name=self.portal_name,
                                    source_url=full_url,
                                    title=title[:255],
                                    document_category=doc_cat,
                                    exam_category=self.default_exam_category,
                                    exam_name=exam_name,
                                    exam_year=inferred_yr,
                                    subject=subj_name[:100],
                                    raw_metadata={
                                        "seed_url": target_url, 
                                        "link_label": link_label,
                                        "is_sample_paper": doc_cat == DocumentCategory.SAMPLE_QUESTION_PAPER
                                    },
                                )
                            )

                # Standalone PDF links
                for a_tag in soup.find_all("a", href=True):
                    if len(discovered) >= max_resources:
                        break
                    href = a_tag["href"].strip()
                    full_url = urljoin(target_url, href)
                    if not self.is_allowed_url(full_url) or full_url in seen_urls:
                        continue
                    if not full_url.lower().endswith(".pdf"):
                        continue

                    title = re.sub(r"\s+", " ", a_tag.get_text()).strip() or full_url.split("/")[-1]
                    seen_urls.add(full_url)
                    
                    if "sqp" in full_url.lower() or "sample" in title.lower():
                        doc_cat = DocumentCategory.SAMPLE_QUESTION_PAPER
                    elif "ms" in full_url.lower() or "marking" in title.lower():
                        doc_cat = DocumentCategory.MARKING_SCHEME
                    else:
                        doc_cat = self.classify_document(title, full_url)

                    inferred_yr = self.infer_year(f"{title} {full_url}")
                    if years and inferred_yr and inferred_yr not in years:
                        continue

                    exam_name = "cbse-10" if "classx" in full_url.lower() else "cbse-12"
                    discovered.append(
                        DiscoveredResource(
                            portal_id=self.portal_id,
                            portal_name=self.portal_name,
                            source_url=full_url,
                            title=title[:255],
                            document_category=doc_cat,
                            exam_category=self.default_exam_category,
                            exam_name=exam_name,
                            exam_year=inferred_yr,
                            raw_metadata={
                                "seed_url": target_url,
                                "is_sample_paper": doc_cat == DocumentCategory.SAMPLE_QUESTION_PAPER
                            },
                        )
                    )
            except Exception as exc:
                logger.warning("CBSE crawl error for %s: %s", target_url, exc)

        cat_priority = {
            DocumentCategory.QUESTION_PAPER: 0,
            DocumentCategory.SAMPLE_QUESTION_PAPER: 1,
            DocumentCategory.MARKING_SCHEME: 2,
            DocumentCategory.FINAL_ANSWER_KEY: 3,
            DocumentCategory.PROVISIONAL_ANSWER_KEY: 4,
            DocumentCategory.ANSWER_KEY: 5,
            DocumentCategory.SYLLABUS: 6,
            DocumentCategory.EXAM_NOTIFICATION: 7,
            DocumentCategory.PUBLIC_NOTICE: 8,
            DocumentCategory.OTHER: 9,
            DocumentCategory.PORTAL_INDEX: 10,
        }
        discovered.sort(key=lambda r: (cat_priority.get(r.document_category, 99), r.title))
        return discovered[:max_resources]


class SSCPortalAdapter(BasePortalAdapter):
    """Discovers Staff Selection Commission (SSC CGL/CHSL) papers and notices."""

    portal_id = "ssc_exams"
    portal_name = "Staff Selection Commission (SSC)"
    allowed_domains = {"ssc.gov.in", "ssc.nic.in"}
    default_exam_category = "central_govt"
    default_exam_name = "ssc-cgl"

    CRAWL_TARGETS = [
        "https://ssc.gov.in/candidate-corner/tentative-answer-keys",
    ]

    async def discover_resources(
        self,
        client: httpx.AsyncClient,
        years: list[int] | None = None,
        max_resources: int = 15,
    ) -> list[DiscoveredResource]:
        discovered: list[DiscoveredResource] = []
        seen_urls: set[str] = set()

        for target_url in self.CRAWL_TARGETS:
            if len(discovered) >= max_resources:
                break
            try:
                resp = await client.get(target_url, timeout=15.0, follow_redirects=True)
                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                for a_tag in soup.find_all("a", href=True):
                    if len(discovered) >= max_resources:
                        break
                    href = a_tag["href"].strip()
                    full_url = urljoin(target_url, href)
                    if not self.is_allowed_url(full_url) or full_url in seen_urls:
                        continue

                    title = re.sub(r"\s+", " ", a_tag.get_text()).strip() or full_url.split("/")[-1]
                    if not (full_url.lower().endswith(".pdf") or "cgl" in title.lower() or "answer" in title.lower()):
                        continue

                    seen_urls.add(full_url)
                    doc_cat = self.classify_document(title, full_url)
                    inferred_yr = self.infer_year(f"{title} {full_url}")
                    if years and inferred_yr and inferred_yr not in years:
                        continue

                    discovered.append(
                        DiscoveredResource(
                            portal_id=self.portal_id,
                            portal_name=self.portal_name,
                            source_url=full_url,
                            title=title[:255],
                            document_category=doc_cat,
                            exam_category=self.default_exam_category,
                            exam_name=self.default_exam_name,
                            exam_year=inferred_yr,
                            raw_metadata={"seed_url": target_url},
                        )
                    )
            except Exception as exc:
                logger.warning("SSC crawl error for %s: %s", target_url, exc)

        return discovered
