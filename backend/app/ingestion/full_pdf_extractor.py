"""Full-PDF question discovery and idempotent insertion for digital and scanned PDFs."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
from typing import Any
import uuid

import fitz
from sqlalchemy import text
from sqlalchemy.orm import Session


_Q_START_RE = re.compile(
    r"^\s*(?:Q\.?\s*(\d{1,3})(?:\s*[\.\):]|\s+)|(\d{1,3})\s*\.\s+(?=[A-Z0-9\(]))",
    re.MULTILINE,
)
_OPT_RE = re.compile(r"^\s*[\(\[]?([A-D1-4])[\)\]\.]\s+(.+)$", re.MULTILINE)
_NTA_OPT_RE = re.compile(r"^\s*(\d{7,12})\.\s+(.+)$", re.MULTILINE)
_NTA_QID_RE = re.compile(r"Question\s*(?:ID|No\.?)\s*[:\-]?\s*(\d{1,12})", re.IGNORECASE)


def normalize_stem_hash(stem: str) -> str:
    """Return a stable SHA-256 hash of a normalized question stem."""
    norm = re.sub(r"\s+", " ", (stem or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


@dataclass
class DiscoveredQuestion:
    question_number: int
    source_page_number: int
    question_type: str  # "mcq_single" | "numerical"
    stem_markdown: str
    options: list[dict[str, str]] = field(default_factory=list)
    stem_hash: str = ""
    source_question_key: str = ""


class FullPdfQuestionExtractor:
    """Discovers questions across all PDF pages and inserts missing records idempotently."""

    def __init__(self, *, ocr_fallback_fn: Any | None = None) -> None:
        self._ocr_fallback_fn = ocr_fallback_fn or self._default_gemini_ocr_fallback

    @staticmethod
    def _default_gemini_ocr_fallback(pg: fitz.Page, page_num: int) -> str:
        """Render scanned page at 150 DPI and transcribe text via Gemini Vision with quota & cache."""
        from app.core.config import get_settings
        from app.ingestion.quota_manager import GeminiResponseCache, get_quota_manager

        settings = get_settings()
        if not settings.gemini_api_key:
            return ""
        pix = pg.get_pixmap(dpi=150)
        img_bytes = pix.tobytes("png")
        img_sha = hashlib.sha256(img_bytes).hexdigest()

        cache = GeminiResponseCache()
        cache_key = cache.build_key(settings.gemini_model, "ocr_page_v1", {"page": page_num, "img_sha256": img_sha})
        cached = cache.get(cache_key)
        if cached is not None and isinstance(cached.get("text"), str):
            get_quota_manager().record_cache_hit()
            return cached["text"]

        import time
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key)
        part = types.Part.from_bytes(data=img_bytes, mime_type="image/png")
        txt = ""
        for attempt in range(1, 4):
            get_quota_manager().check_and_consume(1)
            try:
                resp = client.models.generate_content(
                    model=settings.gemini_model,
                    contents=["Transcribe all exam questions and options (A/B/C/D or 1/2/3/4) on this page verbatim. Preserve Q.N numbering.", part],
                )
                txt = getattr(resp, "text", None) or ""
                break
            except Exception as exc:
                if attempt == 3:
                    raise
                time.sleep(2.0 * attempt)
        if txt.strip():
            cache.set(cache_key, {"text": txt}, dry_run=False)
        return txt

    def discover_questions(
        self,
        doc: fitz.Document,
        *,
        raw_file_id: uuid.UUID,
    ) -> list[DiscoveredQuestion]:
        """Discover questions across all pages (digital text blocks + optional OCR fallback)."""
        discovered: list[DiscoveredQuestion] = []
        current: DiscoveredQuestion | None = None

        for page_idx in range(len(doc)):
            pg = doc[page_idx]
            page_num = page_idx + 1
            pw = pg.rect.width
            blocks = pg.get_text("blocks")
            # Multi-column aware sort: left column (x0 < pw*0.48) then right column
            blocks_sorted = sorted(
                [b for b in blocks if (b[4] or "").strip()],
                key=lambda b: (0 if b[0] < pw * 0.48 else 1, b[1], b[0]),
            )
            page_text = "\n".join((b[4] or "").strip() for b in blocks_sorted)

            if len(page_text.strip()) < 20 and self._ocr_fallback_fn is not None:
                page_text = self._ocr_fallback_fn(pg, page_num) or ""

            if not page_text.strip():
                continue

            matches = list(_Q_START_RE.finditer(page_text))
            nta_opts = list(_NTA_OPT_RE.finditer(page_text))
            if not matches and nta_opts:
                # NTA 2021 response-sheet format: stem followed by **Options :** and 7-12 digit Option IDs
                qid_m = _NTA_QID_RE.search(page_text)
                q_num = int(qid_m.group(1)) if qid_m else (len(discovered) + 1)
                opt_header = re.search(r"\*{0,2}\s*Options\s*:\s*\*{0,2}", page_text, re.IGNORECASE)
                stem_end = opt_header.start() if opt_header else nta_opts[0].start()
                stem_part = re.sub(r"^Based on the image provided[^\n]*\n+", "", page_text[:stem_end].strip()).strip()
                opts = [
                    {"label": chr(65 + idx), "text": m.group(2).strip(), "nta_option_id": m.group(1)}
                    for idx, m in enumerate(nta_opts[:4])
                ]
                q_type = "mcq_single" if len(opts) >= 2 else "numerical"
                q_obj = DiscoveredQuestion(
                    question_number=q_num,
                    source_page_number=page_num,
                    question_type=q_type,
                    stem_markdown=stem_part,
                    options=opts,
                    stem_hash=normalize_stem_hash(stem_part),
                    source_question_key=f"{raw_file_id}:p{page_num}:nta:{q_num}",
                )
                discovered.append(q_obj)
                current = q_obj
                continue

            if not matches:
                # Continuation of previous question across page boundary
                if current is not None:
                    current.stem_markdown = (current.stem_markdown + "\n" + page_text.strip()).strip()
                    current.stem_hash = normalize_stem_hash(current.stem_markdown)
                continue

            for idx, m in enumerate(matches):
                q_num = int(m.group(1) or m.group(2))
                start = m.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(page_text)
                chunk = page_text[start:end].strip()

                opts: list[dict[str, str]] = []
                stem_part = chunk
                opt_matches = list(_OPT_RE.finditer(chunk))
                if opt_matches:
                    stem_part = chunk[: opt_matches[0].start()].strip()
                    label_map = {"1": "A", "2": "B", "3": "C", "4": "D"}
                    for om in opt_matches:
                        lbl = label_map.get(om.group(1), om.group(1).upper())
                        opts.append({"label": lbl, "text": om.group(2).strip()})

                q_type = "mcq_single" if len(opts) >= 2 else "numerical"
                q_obj = DiscoveredQuestion(
                    question_number=q_num,
                    source_page_number=page_num,
                    question_type=q_type,
                    stem_markdown=stem_part,
                    options=opts,
                    stem_hash=normalize_stem_hash(stem_part),
                    source_question_key=f"{raw_file_id}:p{page_num}:q{q_num}",
                )
                discovered.append(q_obj)
                current = q_obj

        return discovered

    def insert_missing_questions(
        self,
        db: Session,
        *,
        raw_file_id: uuid.UUID,
        discovered: list[DiscoveredQuestion],
        dry_run: bool = True,
    ) -> dict[str, int]:
        """Idempotently insert missing questions and options without overwriting existing records."""
        existing_rows = db.execute(
            text("""
                SELECT question_id, stem_markdown, format_data, subject_id
                FROM exam_data.questions
                WHERE raw_file_id = :fid
            """),
            {"fid": raw_file_id},
        ).fetchall()

        default_subject_id = next(
            (getattr(r, "subject_id", None) for r in existing_rows if getattr(r, "subject_id", None) is not None),
            None,
        )
        if default_subject_id is None and not dry_run:
            default_subject_id = db.execute(text("SELECT subject_id FROM exam_data.subjects LIMIT 1")).scalar()

        existing_hashes = {normalize_stem_hash(r.stem_markdown or "") for r in existing_rows}
        existing_keys = {
            (r.format_data or {}).get("source_question_key")
            for r in existing_rows
            if isinstance(r.format_data, dict) and (r.format_data or {}).get("source_question_key")
        }

        inserted = 0
        skipped_existing = 0
        for q in discovered:
            if q.source_question_key in existing_keys or q.stem_hash in existing_hashes:
                skipped_existing += 1
                continue
            if not dry_run:
                qid = uuid.uuid4()
                fd = {"source_question_key": q.source_question_key, "stem_hash": q.stem_hash}
                db.execute(
                    text("""
                        INSERT INTO exam_data.questions
                            (question_id, raw_file_id, subject_id, language_code, has_latex, answer_payload, difficulty, blooms_level, content_hash, validation_issues, question_type, stem_markdown, format_data, validation_status, source_page_number)
                        VALUES
                            (:qid, :fid, :sid, 'en', FALSE, '{}'::jsonb, 'medium', 'apply', :chash, '[]'::jsonb, :qtype, :stem, CAST(:fd AS jsonb), 'unverified', :pnum)
                    """),
                    {
                        "qid": qid,
                        "fid": raw_file_id,
                        "sid": default_subject_id,
                        "chash": q.stem_hash,
                        "qtype": q.question_type,
                        "stem": q.stem_markdown,
                        "fd": json.dumps(fd),
                        "pnum": q.source_page_number,
                    },
                )
                seen_labels = set()
                for idx, opt in enumerate(q.options):
                    if opt["label"] in seen_labels:
                        continue
                    seen_labels.add(opt["label"])
                    db.execute(
                        text("""
                            INSERT INTO exam_data.question_options
                                (option_id, question_id, option_label, option_text, is_correct, display_order)
                            VALUES
                                (:oid, :qid, :lbl, :txt, FALSE, :dord)
                        """),
                        {"oid": uuid.uuid4(), "qid": qid, "lbl": opt["label"], "txt": opt["text"], "dord": idx + 1},
                    )
            inserted += 1
            existing_hashes.add(q.stem_hash)
            existing_keys.add(q.source_question_key)

        if not dry_run and inserted > 0:
            db.commit()
        return {"discovered": len(discovered), "inserted": inserted, "skipped_existing": skipped_existing}
