"""Phase 1 & Phase 2: Historical JEE Main Paper 1 (B.E./B.Tech) Discovery, Download & Source Verification.

Strictly adheres to Phase 1 and Phase 2 requirements:
- Downloads previous-year JEE Main Paper 1 (B.E./B.Tech) PDFs covering 2021-2025 across Physics, Chemistry, and Mathematics.
- Excludes Paper 2 (B.Arch / B.Planning), JEE Advanced, NEET, or unrelated papers.
- Organizes files by year, date, and shift under backend/sample_data/jee_main_papers/<year>/<date>_<shift>/.
- Verifies every PDF with MagikaFileIdentifier, pypdfium2/DoclingPDFParser, SHA-256 deduplication, header inspection, and read-only Supabase duplicate check.
- Generates backend/sample_data/jee_main_papers/source_manifest.json without writing to the database.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse
import zlib

from bs4 import BeautifulSoup
import httpx
import pypdfium2 as pdfium
from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.session import get_session_factory
from app.ingestion.identifiers import get_file_identifier
from app.models.exam_data import ExamPaper
from app.models.storage import StoredFile

BASE_OUTPUT_DIR = BACKEND_DIR / "sample_data" / "jee_main_papers"
MANIFEST_PATH = BASE_OUTPUT_DIR / "source_manifest.json"

CAREERS360_ARCHIVE_URL = "https://engineering.careers360.com/articles/jee-main-question-papers"
CAREERS360_PHYSICS_5YR_INDEX = "https://cache.careers360.mobi/media/ebook_pdfs/2026/11/4/Last%205%20year%20JEE%20Main%20Physics%20Question%20Paper.pdf"
CAREERS360_MATHS_5YR_INDEX = "https://cache.careers360.mobi/media/ebook_pdfs/2026/11/4/Last%205%20year%20JEE%20Main%20Maths%20Question%20Paper.pdf"

# Verified 2023 date-wise Paper 1 (B.E./B.Tech) official NTA question paper PDFs (excluding Jan 28 B.Arch)
VERIFIED_2023_DATE_PAPERS = [
    ("JEE Main 2023 January 24 Question Paper", "2023-01-24", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-January-24-Question-Paper-and-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-january-24-question-paper-answer-key"),
    ("JEE Main 2023 January 25 Question Paper", "2023-01-25", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-January-25-Question-Paper-and-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-january-25-question-paper-answer-key"),
    ("JEE Main 2023 January 29 Question Paper", "2023-01-29", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-January-29-Question-Paper-and-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-january-29-question-paper-answer-key"),
    ("JEE Main 2023 January 30 Question Paper", "2023-01-30", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Mains-2023-January-30-Question-Paper-and-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-january-30-question-paper-answer-key"),
    ("JEE Main 2023 January 31 Question Paper", "2023-01-31", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Mains-2023-January-31-Question-Paper-and-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-january-31-question-paper-answer-key"),
    ("JEE Main 2023 February 1 Question Paper", "2023-02-01", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-February-1-Question-Paper-and-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-february-1-question-paper-answer-key"),
    ("JEE Main 2023 April 6 Question Paper", "2023-04-06", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-April-6-Question-Paper-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-april-6-question-paper-answer-key"),
    ("JEE Main 2023 April 8 Question Paper", "2023-04-08", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-April-8-Question-Paper-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-april-8-question-paper-answer-key"),
    ("JEE Main 2023 April 10 Question Paper", "2023-04-10", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-April-10-Question-Paper-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-april-10-question-paper-answer-key"),
    ("JEE Main 2023 April 11 Question Paper", "2023-04-11", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-April-11-Question-Paper-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-april-11-question-paper-answer-key"),
    ("JEE Main 2023 April 12 Question Paper", "2023-04-12", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-April-12-Question-Paper-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-april-12-question-paper-Answer-Key".replace("Answer-Key", "answer-key")),
    ("JEE Main 2023 April 13 Question Paper", "2023-04-13", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-April-13-Question-Paper-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-april-13-question-paper-answer-key"),
    ("JEE Main 2023 April 15 Question Paper", "2023-04-15", "shift-1-and-2", "https://cache.careers360.mobi/media/private/ebooks/pdf/2023/Sep/13/JEE-Main-2023-April-15-Question-Paper-Answer-Key.pdf", "https://engineering.careers360.com/download/sample-papers/jee-main-2023-april-15-question-paper-answer-key"),
]

# Full native-text 2021 & 2025 official question paper bundles (Physics, Chemistry, Mathematics)
VERIFIED_TEXT_BUNDLES = [
    ("JEE Main 2021 February Session Official Question Papers (6 Shifts, Physics/Chemistry/Mathematics)", 2021, "2021-02-24_to_26", "all-shifts", "https://cache.careers360.mobi/media/private/ebooks/pdf/2022/May/27/JEE-Main-February-2021-Official-Question-Papers_cp1xZN2.pdf", "https://engineering.careers360.com/download/ebooks/jee-main-february-2021-official-question-papers-detailed-solutions"),
    ("JEE Main 2021 March Session Official Question Papers (6 Shifts, Physics/Chemistry/Mathematics)", 2021, "2021-03-16_to_18", "all-shifts", "https://cache.careers360.mobi/media/private/ebooks/pdf/2022/May/27/JEE-Main-March-2021-Official-Question-Papers.pdf", "https://engineering.careers360.com/download/ebooks/jee-main-march-2021-official-question-papers-detailed-solutions"),
    ("JEE Main 2025 January Session Official Question Papers (Physics/Chemistry/Mathematics)", 2025, "2025-01-22_to_29", "all-shifts", "https://cache.careers360.mobi/media/private/ebooks/pdf/2025/Mar/26/ilovepdf_merged_3.pdf", "https://engineering.careers360.com/download/ebooks/jee-main-2025-january-session-official-question-paper-detailed-solution"),
    ("JEE Main 2025 April Session Question Paper with Solution (Physics/Chemistry/Mathematics)", 2025, "2025-04-02_to_08", "all-shifts", "https://cache.careers360.mobi/media/private/ebooks/pdf/2025/May/9/JEE_Main_2025_-_April_Session_Question_Paper_with_Solution.pdf", "https://engineering.careers360.com/download/ebooks/jee-main-2025-april-session-question-paper-solution"),
]

MONTH_MAP = {
    "january": 1, "jan": 1, "janauary": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4, "apri": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9,
}


def _extract_embedded_pdf_urls(pdf_bytes: bytes) -> list[str]:
    urls = set()
    for m in re.findall(rb'https?://[^\s()<>"]+\.pdf', pdf_bytes, flags=re.I):
        urls.add(m.decode("latin-1", errors="ignore"))
    for stream_match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, flags=re.S):
        raw = stream_match.group(1)
        try:
            dec = zlib.decompress(raw)
            for m in re.findall(rb'https?://[^\s()<>"]+\.pdf', dec, flags=re.I):
                urls.add(m.decode("latin-1", errors="ignore"))
        except Exception:
            pass
    return sorted(u for u in urls if "cache.careers360.mobi" in u)


def _parse_year_date_shift_from_label(label: str, url: str) -> tuple[int | None, str, str]:
    combined = f"{label} {unquote(url).split('/')[-1].replace('_', ' ').replace('-', ' ')}"
    year_m = re.search(r"\b(202[1-5])\b", combined)
    year = int(year_m.group(1)) if year_m else None

    # Shift parsing
    shift = "shift-1"
    low = combined.lower()
    if any(k in low for k in ["shift 2", "shift- 2", "shift-2", "shift2", "shift s2", "2nd shift", "evening shift", "evening"]):
        shift = "shift-2"
    elif any(k in low for k in ["shift 1", "shift- 1", "shift-1", "shift1", "shift s1", "1st shift", "morning shift", "morning"]):
        shift = "shift-1"

    # Date parsing
    month_num = None
    day_num = None
    for m_str, m_val in MONTH_MAP.items():
        pat1 = rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{m_str}\b"
        pat2 = rf"\b{m_str}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b"
        m1 = re.search(pat1, low)
        m2 = re.search(pat2, low)
        if m1:
            day_num = int(m1.group(1))
            month_num = m_val
            break
        if m2:
            day_num = int(m2.group(1))
            month_num = m_val
            break

    if year and month_num and day_num and 1 <= day_num <= 31:
        date_str = f"{year:04d}-{month_num:02d}-{day_num:02d}"
    elif year:
        date_str = f"{year:04d}-unknown-date"
    else:
        date_str = "unknown-date"

    return year, date_str, shift


def discover_candidate_pdfs() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Discover all JEE Main Paper 1 PDFs (2021-2025) and record excluded Paper 2 files."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }
    candidates: list[dict[str, Any]] = []
    excluded_sources: list[dict[str, Any]] = []

    with httpx.Client(headers=headers, follow_redirects=True, timeout=30.0) as client:
        # 1. Main Careers360 Archive Page (Shift-wise 2021, 2022, 2024, 2025)
        r = client.get(CAREERS360_ARCHIVE_URL)
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = " ".join(a.get_text().split())
            prev_h = a.find_previous(["h2", "h3", "h4"])
            heading = " ".join(prev_h.get_text().split())[:100] if prev_h else ""

            # Also check if it's a 2023 B.Arch link to log in excluded_sources
            if "2023" in text and "b-arch" in href.lower():
                excluded_sources.append({
                    "title": text,
                    "source_url": href,
                    "exclusion_reason": "Excluded Paper 2 (B.Arch) link on archive page.",
                })
                continue

            direct_pdf = None
            if "ex_url=" in href:
                parsed = urlparse(href.replace("&amp;", "&"))
                qs = parse_qs(parsed.query)
                if "ex_url" in qs:
                    direct_pdf = unquote(qs["ex_url"][0])
            elif href.lower().endswith(".pdf"):
                direct_pdf = href

            if not direct_pdf:
                continue

            year, date_str, shift = _parse_year_date_shift_from_label(f"{heading} {text}", direct_pdf)
            if year not in (2021, 2022, 2023, 2024, 2025):
                continue

            low_check = f"{text} {direct_pdf}".lower()
            if any(k in low_check for k in ["b. arch", "b_arch", "b. planning", "b_planning", "paper 2", "b-arch"]):
                excluded_sources.append({
                    "year": year,
                    "title": text,
                    "source_url": direct_pdf,
                    "exclusion_reason": "Excluded Paper 2 (B.Arch / B.Planning) per strict Paper 1 filter.",
                })
                continue

            candidates.append({
                "title": text,
                "year": year,
                "exam_date": date_str,
                "shift": shift,
                "subject_scope": ["Physics", "Chemistry", "Mathematics"],
                "paper_category": "shift_combined_paper_1",
                "source_url": direct_pdf,
                "referring_page_url": CAREERS360_ARCHIVE_URL,
                "source_provider": "Careers360 / Official NTA Question Paper & Response Archive",
            })

        # 2. Add the 13 verified 2023 Paper 1 Date-wise Official NTA PDFs
        for title, date_str, shift, pdf_url, ref_page in VERIFIED_2023_DATE_PAPERS:
            candidates.append({
                "title": title,
                "year": 2023,
                "exam_date": date_str,
                "shift": shift,
                "subject_scope": ["Physics", "Chemistry", "Mathematics"],
                "paper_category": "shift_combined_paper_1",
                "source_url": pdf_url,
                "referring_page_url": ref_page,
                "source_provider": "Careers360 / Official NTA Question Paper & Response Archive",
            })

        # 3. Add the 2021 & 2025 Official Native-Text Question Paper Compilations
        for title, year, date_str, shift, pdf_url, ref_page in VERIFIED_TEXT_BUNDLES:
            candidates.append({
                "title": title,
                "year": year,
                "exam_date": date_str,
                "shift": shift,
                "subject_scope": ["Physics", "Chemistry", "Mathematics"],
                "paper_category": "session_native_text_bundle_paper_1",
                "source_url": pdf_url,
                "referring_page_url": ref_page,
                "source_provider": "Careers360 / Official NTA Question Papers with Solutions",
            })

        # 4. Discover Subject-Wise Native-Text Shift PDFs (Physics, Chemistry, Mathematics) across 2022-2025
        #    so every year 2021-2025 has both shift-level archives AND native digital-text subject PDFs ready for Docling
        r_phys_idx = client.get(CAREERS360_PHYSICS_5YR_INDEX)
        r_math_idx = client.get(CAREERS360_MATHS_5YR_INDEX)
        phys_urls = [u for u in _extract_embedded_pdf_urls(r_phys_idx.content) if any(str(y) in u for y in (2022, 2023, 2024, 2025))]
        math_urls = [u for u in _extract_embedded_pdf_urls(r_math_idx.content) if any(str(y) in u for y in (2022, 2023, 2024, 2025))]
        math_by_key: dict[tuple[int | None, str, str], str] = {}
        for mu in math_urls:
            my, md, msh = _parse_year_date_shift_from_label("", mu)
            if my and "unknown" not in md:
                math_by_key[(my, md, msh)] = mu

        # Pick 2 representative shifts per year for Physics, Chemistry, and Mathematics
        selected_subject_shifts_per_year: dict[tuple[int, str], int] = {}
        for pu in phys_urls:
            y, d_str, sh = _parse_year_date_shift_from_label("", pu)
            if y not in (2022, 2023, 2024, 2025) or "unknown" in d_str:
                continue
            if selected_subject_shifts_per_year.get((y, "Physics"), 0) >= 2:
                continue

            # Replace subject token case-sensitively so pu, cu, mu are always distinct URLs
            if "Physics" in pu:
                cu = pu.replace("Physics", "Chemistry")
            elif "physics" in pu:
                cu = pu.replace("physics", "chemistry")
            elif "phys" in pu:
                cu = pu.replace("phys", "chem")
            elif "phy" in pu:
                cu = pu.replace("phy", "chem")
            else:
                continue

            mu = math_by_key.get((y, d_str, sh))
            if not mu:
                if "Physics" in pu:
                    mu = pu.replace("Physics", "Maths")
                elif "physics" in pu:
                    mu = pu.replace("physics", "maths")

            if not cu or not mu or len({pu, cu, mu}) < 3:
                continue

            if client.head(pu).status_code == 200 and client.head(cu).status_code == 200 and client.head(mu).status_code == 200:
                for subj_name, subj_url, ref_idx in [
                    ("Physics", pu, CAREERS360_PHYSICS_5YR_INDEX),
                    ("Chemistry", cu, CAREERS360_PHYSICS_5YR_INDEX),
                    ("Mathematics", mu, CAREERS360_MATHS_5YR_INDEX),
                ]:
                    candidates.append({
                        "title": f"JEE Main {y} {d_str} {sh} {subj_name} Question Paper (Native Digital Text)",
                        "year": y,
                        "exam_date": d_str,
                        "shift": sh,
                        "subject_scope": [subj_name],
                        "paper_category": "subject_wise_native_text_paper_1",
                        "source_url": subj_url,
                        "referring_page_url": ref_idx,
                        "source_provider": "Careers360 Last 5 Years JEE Main Subject Archive",
                    })
                    selected_subject_shifts_per_year[(y, subj_name)] = selected_subject_shifts_per_year.get((y, subj_name), 0) + 1

    return candidates, excluded_sources


async def _download_and_verify_one(
    sem: asyncio.Semaphore,
    client: httpx.AsyncClient,
    cand: dict[str, Any],
    idx: int,
    total: int,
) -> dict[str, Any]:
    url = cand["source_url"]
    year = cand["year"]
    date_str = cand["exam_date"]
    shift = cand["shift"]
    raw_fname = unquote(url.split("/")[-1]).replace(" ", "_")
    if not raw_fname.lower().endswith(".pdf"):
        raw_fname += ".pdf"

    target_dir = BASE_OUTPUT_DIR / str(year) / f"{date_str}_{shift}"
    target_dir.mkdir(parents=True, exist_ok=True)
    local_path = target_dir / raw_fname

    async with sem:
        try:
            if local_path.exists() and local_path.stat().st_size > 1024:
                content = local_path.read_bytes()
            else:
                resp = await client.get(url)
                if resp.status_code != 200:
                    return {
                        **cand,
                        "verification_status": "failed_download",
                        "http_status": resp.status_code,
                        "error": f"HTTP {resp.status_code}",
                    }
                content = resp.content
                local_path.write_bytes(content)
        except Exception as exc:
            return {
                **cand,
                "verification_status": "failed_download",
                "error": str(exc),
            }

    sha256_hex = hashlib.sha256(content).hexdigest()
    file_size = len(content)

    # 1. Magika verification
    id_res = get_file_identifier().identify_bytes(content, filename=raw_fname)
    is_valid_pdf_magika = id_res.status == "identified" and id_res.detected_file_type == "pdf"

    # 2. PDF readability & header inspection via pypdfium2
    page_count = 0
    sampled_text = ""
    total_sampled_chars = 0
    full_header_text = ""
    try:
        doc = pdfium.PdfDocument(content)
        page_count = len(doc)
        sample_pages = sorted(set([0, 1, 2, min(15, page_count - 1), min(32, page_count - 1), min(45, page_count - 1)]))
        text_chunks = []
        for pno in sample_pages:
            if 0 <= pno < page_count:
                ptxt = doc[pno].get_textpage().get_text_bounded()
                text_chunks.append(ptxt)
        sampled_text = "\n".join(text_chunks)
        total_sampled_chars = len(sampled_text.strip())
        full_header_text = " ".join((doc[0].get_textpage().get_text_bounded() + " " + (doc[1].get_textpage().get_text_bounded() if page_count > 1 else "")).split())[:600]
        doc.close()
    except Exception as exc:
        return {
            **cand,
            "local_path": str(local_path.relative_to(BACKEND_DIR)).replace("\\", "/"),
            "sha256": sha256_hex,
            "file_size_bytes": file_size,
            "verification_status": "corrupt_pdf",
            "error": f"PDF parse failure: {exc}",
        }

    # 3. Inspect header text (pages 1-5) to ensure Paper 1 (B.E./B.Tech) and NOT Paper 2 (B.Arch / B.Planning)
    check_text = ""
    try:
        doc = pdfium.PdfDocument(content)
        check_pages = min(5, page_count)
        check_text = " ".join(doc[i].get_textpage().get_text_bounded() for i in range(check_pages)).lower()
        doc.close()
    except Exception:
        pass
    low_header = f"{full_header_text.lower()} {check_text}"
    if any(k in low_header for k in ["b. arch", "b.arch", "paper 2a", "paper 2b", "b.planning", "b. planning", "aptitude test", "drawing test", "planning based"]):
        return {
            **cand,
            "local_path": str(local_path.relative_to(BACKEND_DIR)).replace("\\", "/"),
            "sha256": sha256_hex,
            "file_size_bytes": file_size,
            "page_count": page_count,
            "header_excerpt": full_header_text[:300],
            "verification_status": "rejected_paper_2",
            "rejection_reason": "Internal PDF content identified Paper 2 (B.Arch / B.Planning).",
        }

    # 4. Determine content extraction modality (digital_text_with_questions vs nta_header_with_image_questions vs full_scanned_image_pdf)
    if total_sampled_chars == 0:
        content_format = "scanned_image_pdf_requires_ocr"
    elif any(k in sampled_text for k in ["Option 1:", "Statement I", "Solution:", "Correct Answer:"]):
        content_format = "native_digital_text_questions"
    else:
        content_format = "official_nta_metadata_text_with_embedded_question_images"

    print(f"[{idx:03d}/{total:03d}] VERIFIED {year} {date_str} {shift} ({raw_fname}) -> pages={page_count}, format={content_format}")

    return {
        **cand,
        "filename": raw_fname,
        "local_path": str(local_path.relative_to(BACKEND_DIR)).replace("\\", "/"),
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
        "sha256": sha256_hex,
        "file_size_bytes": file_size,
        "magika_file_type": id_res.detected_file_type,
        "magika_mime_type": id_res.mime_type,
        "is_valid_pdf": is_valid_pdf_magika and page_count > 0,
        "page_count": page_count,
        "content_format": content_format,
        "header_excerpt": full_header_text[:300],
        "verified_exam": "JEE Main",
        "verified_paper": "Paper 1 (B.E./B.Tech)",
        "verification_status": "verified_paper_1" if (is_valid_pdf_magika and page_count > 0) else "invalid",
    }


async def run_pipeline() -> None:
    print("=== PHASE 1: DISCOVERING HISTORICAL JEE MAIN PAPER 1 SOURCES (2021-2025) ===")
    candidates, excluded_sources = discover_candidate_pdfs()
    print(f"Discovered {len(candidates)} candidate JEE Main Paper 1 PDFs (excluded {len(excluded_sources)} Paper 2 links upfront).")

    sem = asyncio.Semaphore(8)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }
    async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=60.0) as client:
        tasks = [
            _download_and_verify_one(sem, client, cand, i + 1, len(candidates))
            for i, cand in enumerate(candidates)
        ]
        results = await asyncio.gather(*tasks)

    # Check existing live Supabase database (read-only) for existing SHA-256 or paper records
    existing_db_hashes: set[str] = set()
    existing_db_papers: list[dict[str, Any]] = []
    try:
        session_factory = get_session_factory()
        with session_factory() as session:
            for sf in session.execute(select(StoredFile)).scalars().all():
                if sf.sha256_checksum:
                    existing_db_hashes.add(sf.sha256_checksum)
            for ep in session.execute(select(ExamPaper)).scalars().all():
                existing_db_papers.append({
                    "paper_id": str(ep.paper_id),
                    "title": ep.title,
                    "paper_code": ep.paper_code,
                })
    except Exception as exc:
        print(f"Warning: Read-only DB check failed: {exc}")

    # Deduplicate by SHA-256 and separate verified Paper 1 vs rejected Paper 2 vs duplicates
    seen_sha256: dict[str, str] = {}
    verified_papers: list[dict[str, Any]] = []
    duplicate_files: list[dict[str, Any]] = []
    rejected_files: list[dict[str, Any]] = list(excluded_sources)

    for res in results:
        status = res.get("verification_status")
        if status == "rejected_paper_2":
            # Delete local file if it turned out to be Paper 2 inside the PDF header
            lpath = BACKEND_DIR / res["local_path"]
            if lpath.exists():
                lpath.unlink()
            rejected_files.append({
                "year": res.get("year"),
                "title": res.get("title"),
                "source_url": res.get("source_url"),
                "sha256": res.get("sha256"),
                "header_excerpt": res.get("header_excerpt"),
                "exclusion_reason": res.get("rejection_reason"),
            })
            continue

        if status != "verified_paper_1":
            rejected_files.append({
                "year": res.get("year"),
                "title": res.get("title"),
                "source_url": res.get("source_url"),
                "exclusion_reason": res.get("error", f"Failed verification: {status}"),
            })
            continue

        sha = res["sha256"]
        res["already_in_supabase"] = sha in existing_db_hashes
        if sha in seen_sha256:
            duplicate_files.append({
                "year": res.get("year"),
                "title": res.get("title"),
                "source_url": res.get("source_url"),
                "sha256": sha,
                "duplicate_of_local_path": seen_sha256[sha],
            })
            continue

        seen_sha256[sha] = res["local_path"]
        verified_papers.append(res)

    # Compute summary counts by year, subject, and content format
    counts_by_year: dict[str, int] = {str(y): 0 for y in (2021, 2022, 2023, 2024, 2025)}
    counts_by_year_and_subject: dict[str, dict[str, int]] = {
        str(y): {"Physics": 0, "Chemistry": 0, "Mathematics": 0}
        for y in (2021, 2022, 2023, 2024, 2025)
    }
    counts_by_format: dict[str, int] = {}

    for vp in verified_papers:
        ystr = str(vp["year"])
        counts_by_year[ystr] = counts_by_year.get(ystr, 0) + 1
        for subj in vp.get("subject_scope", []):
            if subj in counts_by_year_and_subject[ystr]:
                counts_by_year_and_subject[ystr][subj] += 1
        fmt = vp.get("content_format", "unknown")
        counts_by_format[fmt] = counts_by_format.get(fmt, 0) + 1

    manifest = {
        "manifest_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "exam_name": "JEE Main",
        "paper_type": "Paper 1 (B.E./B.Tech)",
        "years_covered": [2021, 2022, 2023, 2024, 2025],
        "subjects_covered": ["Physics", "Chemistry", "Mathematics"],
        "summary": {
            "total_candidates_discovered": len(candidates),
            "total_verified_unique_pdfs": len(verified_papers),
            "total_duplicates_skipped": len(duplicate_files),
            "total_rejected_or_paper2_excluded": len(rejected_files),
            "already_ingested_in_supabase": sum(1 for vp in verified_papers if vp.get("already_in_supabase")),
            "verified_pdfs_by_year": counts_by_year,
            "verified_pdfs_by_year_and_subject": counts_by_year_and_subject,
            "verified_pdfs_by_content_format": counts_by_format,
            "existing_supabase_papers_count": len(existing_db_papers),
        },
        "verified_pdfs": verified_papers,
        "duplicates_skipped": duplicate_files,
        "excluded_and_rejected": rejected_files,
    }

    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== PHASE 2 SOURCE VERIFICATION SUMMARY ===")
    print(json.dumps(manifest["summary"], indent=2))
    print(f"Manifest saved to: {MANIFEST_PATH}")


if __name__ == "__main__":
    asyncio.run(run_pipeline())
