"""NEET UG scanned-PDF OCR extractor reusing PaddleOCRParser and PyMuPDF."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import time
from typing import Any
import uuid

import fitz  # PyMuPDF

from app.core.logging import get_logger
from app.ingestion.parsers import PaddleOCRParser, get_ocr_parser

logger = get_logger(__name__)

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_QUESTION_START_RE = re.compile(r"^\s*(\d{1,3})\s*[\.\)]\s+(.+)$")
_OPTION_RE = re.compile(r"(?:^|\s)\(([1-4A-Da-d])\)\s*(.+?)(?=(?:\s*\([1-4A-Da-d]\)\s*)|$)")
_MATH_RE = re.compile(r"(\\frac|\\sqrt|\\theta|\\alpha|\\beta|[=×÷±≤≥→^_])")


def is_hindi_dominant(text: str) -> bool:
    """Return True if the line contains Devanagari script (Hindi duplicate)."""
    return bool(_DEVANAGARI_RE.search(text or ""))


def infer_neet_subject(question_number: int, page_text: str = "") -> str:
    """Infer NEET UG subject from section headers or standard 2020 180-Q numbering."""
    upper = (page_text or "").upper()
    if "BOTANY" in upper or "ZOOLOGY" in upper or "BIOLOGY" in upper:
        if 91 <= question_number <= 180:
            return "Biology"
    if 1 <= question_number <= 45:
        return "Physics"
    if 46 <= question_number <= 90:
        return "Chemistry"
    if 91 <= question_number <= 200:
        return "Biology"
    return "Unknown"


@dataclass
class NeetExtractedQuestion:
    """Structured NEET UG question extracted from scanned PDF OCR."""

    question_id: str
    exam_name: str
    subject: str
    question_number: int
    question_type: str
    stem_markdown: str
    options: list[dict[str, str]]
    source_page_number: int
    raw_file_id: str | None
    ocr_confidence: float
    has_math: bool
    needs_review: bool
    verification_status: str = "needs_review"
    review_reasons: list[str] = field(default_factory=list)


@dataclass
class NeetOcrDryRunReport:
    """Summary metrics for a NEET UG scanned-PDF OCR run."""

    total_pages: int
    pages_processed: int
    ocr_failures: int
    questions: list[NeetExtractedQuestion]
    duplicates_skipped: int
    subject_distribution: dict[str, int]
    options_complete_count: int
    needs_review_count: int
    confidence_buckets: dict[str, int]


class NeetOcrExtractor:
    """Extracts structured English NEET UG questions from scanned PDFs via PaddleOCR."""

    def __init__(
        self,
        ocr_parser: PaddleOCRParser | None = None,
        dpi: int = 180,
    ) -> None:
        self._ocr_parser = ocr_parser
        self.dpi = dpi

    def _get_ocr(self) -> PaddleOCRParser:
        if self._ocr_parser is None:
            self._ocr_parser = get_ocr_parser("en")
        return self._ocr_parser

    def extract_from_pdf_bytes(
        self,
        pdf_bytes: bytes,
        *,
        raw_file_id: str | None = None,
        max_pages: int | None = None,
        page_numbers: list[int] | None = None,
        cache_dir: Path | None = None,
    ) -> NeetOcrDryRunReport:
        """Render scanned PDF pages, run PaddleOCR, filter Hindi, and segment questions."""
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        total_pages = len(doc)
        if page_numbers is not None:
            target_pages = [p for p in page_numbers if 1 <= p <= total_pages]
        else:
            limit = min(total_pages, max_pages) if max_pages else total_pages
            target_pages = list(range(1, limit + 1))

        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)

        ocr = self._get_ocr()
        pages_processed = 0
        ocr_failures = 0
        questions: list[NeetExtractedQuestion] = []
        seen_q_nums: set[int] = set()
        duplicates_skipped = 0

        for idx, page_num in enumerate(target_pages, 1):
            t0 = time.monotonic()
            cache_file = cache_dir / f"page_{page_num:03d}.json" if cache_dir else None
            raw_blocks: list[tuple[str, float]] = []
            from_cache = False

            if cache_file is not None and cache_file.exists():
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                raw_blocks = [(b["text"], float(b["confidence"])) for b in cached.get("blocks", [])]
                pages_processed += 1
                from_cache = True
            else:
                try:
                    page = doc[page_num - 1]
                    pix = page.get_pixmap(dpi=self.dpi)
                    img_bytes = pix.tobytes("png")
                    ocr_res = ocr.ocr_image_bytes(img_bytes, filename=f"page_{page_num}.png")
                    for ocr_page in getattr(ocr_res, "pages", []) or []:
                        for block in getattr(ocr_page, "blocks", []) or []:
                            raw_blocks.append(((block.text or "").strip(), float(block.confidence)))
                    if cache_file is not None:
                        cache_file.write_text(
                            json.dumps(
                                {
                                    "page_number": page_num,
                                    "blocks": [{"text": t, "confidence": c} for t, c in raw_blocks],
                                },
                                ensure_ascii=False,
                                indent=2,
                            ),
                            encoding="utf-8",
                        )
                    pages_processed += 1
                except Exception as exc:
                    logger.warning("OCR failed on page %d: %s", page_num, exc)
                    ocr_failures += 1
                    continue

            english_lines = [
                (txt, conf) for txt, conf in raw_blocks if txt and not is_hindi_dominant(txt)
            ]
            elapsed = time.monotonic() - t0
            print(
                f"Page {page_num} ({idx}/{len(target_pages)}): elapsed={elapsed:.1f}s, "
                f"cached={from_cache}, raw_blocks={len(raw_blocks)}, english_lines={len(english_lines)}",
                flush=True,
            )

            page_text = "\n".join(t for t, _ in english_lines)
            parsed = self._segment_page_questions(
                english_lines=english_lines,
                page_text=page_text,
                page_num=page_num,
                raw_file_id=raw_file_id,
            )
            for q in parsed:
                if q.question_number in seen_q_nums:
                    duplicates_skipped += 1
                    continue
                seen_q_nums.add(q.question_number)
                questions.append(q)

        subject_dist: dict[str, int] = {}
        options_complete = 0
        needs_review_count = 0
        conf_buckets = {"high_ge_0.85": 0, "medium_0.65_0.85": 0, "low_lt_0.65": 0}

        for q in questions:
            subject_dist[q.subject] = subject_dist.get(q.subject, 0) + 1
            if len(q.options) == 4:
                options_complete += 1
            if q.needs_review:
                needs_review_count += 1
            if q.ocr_confidence >= 0.85:
                conf_buckets["high_ge_0.85"] += 1
            elif q.ocr_confidence >= 0.65:
                conf_buckets["medium_0.65_0.85"] += 1
            else:
                conf_buckets["low_lt_0.65"] += 1

        return NeetOcrDryRunReport(
            total_pages=total_pages,
            pages_processed=pages_processed,
            ocr_failures=ocr_failures,
            questions=questions,
            duplicates_skipped=duplicates_skipped,
            subject_distribution=subject_dist,
            options_complete_count=options_complete,
            needs_review_count=needs_review_count,
            confidence_buckets=conf_buckets,
        )

    def _segment_page_questions(
        self,
        *,
        english_lines: list[tuple[str, float]],
        page_text: str,
        page_num: int,
        raw_file_id: str | None,
    ) -> list[NeetExtractedQuestion]:
        """Segment English OCR lines on a page into structured NEET UG questions."""
        results: list[NeetExtractedQuestion] = []
        current_num: int | None = None
        current_lines: list[str] = []
        current_confs: list[float] = []

        def flush() -> None:
            if current_num is None or not current_lines:
                return
            joined = " ".join(current_lines).strip()
            avg_conf = sum(current_confs) / len(current_confs) if current_confs else 0.0
            options: list[dict[str, str]] = []
            for m in _OPTION_RE.finditer(joined):
                options.append({"label": m.group(1).upper(), "text": m.group(2).strip()})
            stem = _OPTION_RE.split(joined)[0].strip() if options else joined
            reasons: list[str] = []
            if len(options) != 4:
                reasons.append(f"incomplete_options:{len(options)}")
            if avg_conf < 0.75:
                reasons.append(f"low_ocr_confidence:{avg_conf:.2f}")
            if len(stem) < 15:
                reasons.append("short_stem")
            results.append(
                NeetExtractedQuestion(
                    question_id=str(uuid.uuid4()),
                    exam_name="NEET UG",
                    subject=infer_neet_subject(current_num, page_text),
                    question_number=current_num,
                    question_type="mcq_single",
                    stem_markdown=stem,
                    options=options,
                    source_page_number=page_num,
                    raw_file_id=raw_file_id,
                    ocr_confidence=round(avg_conf, 4),
                    has_math=bool(_MATH_RE.search(joined)),
                    needs_review=True,
                    verification_status="needs_review",
                    review_reasons=reasons,
                )
            )

        for line, conf in english_lines:
            m = _QUESTION_START_RE.match(line)
            if m:
                q_num = int(m.group(1))
                if 1 <= q_num <= 200:
                    flush()
                    current_num = q_num
                    current_lines = [m.group(2).strip()]
                    current_confs = [conf]
                    continue
            if current_num is not None:
                current_lines.append(line)
                current_confs.append(conf)

        flush()
        return results
