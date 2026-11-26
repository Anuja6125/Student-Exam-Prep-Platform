"""Deterministic metadata extractor for examination documents (no LLM calls)."""

import re
from typing import Any

from app.ingestion.dispatcher.schemas import DispatchedResourceResult
from app.ingestion.extraction.schemas import (
    ExamCategoryLiteral,
    ExtractedMarkingScheme,
    MetadataConflict,
    MetadataExtractionResult,
    MetadataFieldProvenance,
)
from app.ingestion.transformers.schemas import TransformationMetadataInput

# Ordered catalog of (canonical_exam_name, exam_category, regex_pattern)
_EXAM_PATTERNS: list[tuple[str, ExamCategoryLiteral, re.Pattern[str]]] = [
    ("jee-advanced", "college_entrance", re.compile(r"\bjee[\s_-]*adv(?:anced)?\b", re.I)),
    ("jee-main", "college_entrance", re.compile(r"\bjee[\s_-]*main(?:s)?\b", re.I)),
    ("neet-ug", "college_entrance", re.compile(r"\bneet(?:[\s_-]*ug)?\b", re.I)),
    ("cuet-ug", "college_entrance", re.compile(r"\bcuet(?:[\s_-]*ug)?\b", re.I)),
    ("clat", "college_entrance", re.compile(r"\bclat\b", re.I)),
    ("gate", "college_entrance", re.compile(r"\bgate\b", re.I)),
    ("cat", "college_entrance", re.compile(r"\bcat(?:\s+exam|\s+20\d{2})\b", re.I)),
    ("cbse-class-12", "school_board", re.compile(r"\bcbse[\s_-]*(?:class[\s_-]*)?(?:12|xii)\b", re.I)),
    ("cbse-class-10", "school_board", re.compile(r"\bcbse[\s_-]*(?:class[\s_-]*)?(?:10|x)\b", re.I)),
    ("icse-class-10", "school_board", re.compile(r"\bicse\b", re.I)),
    ("isc-class-12", "school_board", re.compile(r"\bisc[\s_-]*(?:class[\s_-]*)?(?:12|xii)\b", re.I)),
    ("upsc-cse", "central_govt", re.compile(r"\bupsc(?:[\s_-]*(?:cse|civil\s+services|prelims|mains))?\b", re.I)),
    ("ssc-cgl", "central_govt", re.compile(r"\bssc[\s_-]*cgl\b", re.I)),
    ("ssc-chsl", "central_govt", re.compile(r"\bssc[\s_-]*chsl\b", re.I)),
    ("ibps-po", "central_govt", re.compile(r"\bibps[\s_-]*po\b", re.I)),
    ("sbi-po", "central_govt", re.compile(r"\bsbi[\s_-]*po\b", re.I)),
    ("rrb-ntpc", "central_govt", re.compile(r"\brrb[\s_-]*ntpc\b", re.I)),
    ("mpsc-rajyaseva", "state_govt", re.compile(r"\bmpsc(?:[\s_-]*rajyaseva)?\b", re.I)),
    ("uppsc-pcs", "state_govt", re.compile(r"\buppsc\b", re.I)),
    ("bpsc", "state_govt", re.compile(r"\bbpsc\b", re.I)),
    ("tnpsc", "state_govt", re.compile(r"\btnpsc\b", re.I)),
    ("kpsc", "state_govt", re.compile(r"\bkpsc\b", re.I)),
]

_YEAR_RE = re.compile(r"(?:^|[\s_\-/(\[])((?:199\d|20[0-3]\d))(?=$|[\s_\-/)\].])")

_STAGE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("prelims", re.compile(r"\bprelim(?:inary|s)?\b", re.I)),
    ("mains", re.compile(r"\bmain(?:s)?\s+(?:exam|examination|paper)\b|\bmains\b", re.I)),
    ("tier-1", re.compile(r"\btier[\s_-]*(?:1|i)\b", re.I)),
    ("tier-2", re.compile(r"\btier[\s_-]*(?:2|ii)\b", re.I)),
    ("session-1", re.compile(r"\bsession[\s_-]*(?:1|i)\b", re.I)),
    ("session-2", re.compile(r"\bsession[\s_-]*(?:2|ii)\b", re.I)),
    ("board-exam", re.compile(r"\bboard\s+exam(?:ination)?\b", re.I)),
]

# Shift patterns: date+shift, numbered shift, slot, or time-of-day shift
_SHIFT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"\b((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s_-]*\d{1,2}[\s_-]*shift[\s_-]*(?:1|2|3|i|ii|iii))\b",
        re.I,
    ),
    re.compile(r"\b(shift[\s_-]*(?:1|2|3|i|ii|iii))\b", re.I),
    re.compile(r"\b(slot[\s_-]*(?:1|2|3))\b", re.I),
    re.compile(r"\b((?:morning|evening|forenoon|afternoon)[\s_-]*shift)\b", re.I),
    re.compile(r"(?:^|[\s_-])(?:27jan|28jan|29jan|30jan|31jan)[\s_-]*(s[123])\b", re.I),
]

# Paper code patterns: CBSE slash codes (55/1/1), Set-A, Code-F1, GS Paper-1, Paper-I
_PAPER_CODE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(\d{2,3}/\d/\d)\b"),
    re.compile(r"\b(set[\s_-]*[a-d1-4])\b", re.I),
    re.compile(r"\b(code[\s_-]*[a-z]\d?)\b", re.I),
    re.compile(r"\b(gs[\s_-]*paper[\s_-]*(?:1|2|3|4|i|ii|iii|iv))\b", re.I),
    re.compile(r"\b(paper[\s_-]*(?:1|2|i|ii))\b", re.I),
]

_SUBJECT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Physics", re.compile(r"\bphysics\b", re.I)),
    ("Chemistry", re.compile(r"\bchemistry\b", re.I)),
    ("Mathematics", re.compile(r"\bmathematics\b|\bmaths\b", re.I)),
    ("Biology", re.compile(r"\bbiology\b|\bbotany\b|\bzoology\b", re.I)),
    ("Science", re.compile(r"\bscience\b", re.I)),
    ("General Studies", re.compile(r"\bgeneral\s+studies\b|\bgs[\s_-]*paper\b", re.I)),
    ("Indian Polity", re.compile(r"\bindian\s+polity\b|\bpolity\b", re.I)),
    ("Quantitative Aptitude", re.compile(r"\bquantitative\s+aptitude\b", re.I)),
    ("PCM", re.compile(r"(?:^|[\s_\-/])pcm(?=$|[\s_\-/])", re.I)),
    ("PCB", re.compile(r"(?:^|[\s_\-/])pcb(?=$|[\s_\-/])", re.I)),
]

_SECTION_HEADING_RE = re.compile(
    r"^(?:#+\s*)?((?:section|part)\s*[-–:]?\s*(?:[a-f]|[1-6]|i{1,3}|iv|v)(?:\s*[-–:]\s*[^\n]{1,60})?)\s*$",
    re.I | re.M,
)

_POS_MARKS_RE = re.compile(
    r"(?:\+\s*(\d+(?:\.\d+)?)\s*marks?)|(?:(\d+(?:\.\d+)?)\s*marks?\s+for\s+(?:each|every)\s+correct)",
    re.I,
)
_NEG_MARKS_RE = re.compile(
    r"(?:-\s*(\d+(?:\.\d+)?)\s*marks?)|(?:deduct(?:ed)?\s+(\d+(?:\.\d+)?)\s*marks?)|(?:negative\s+marking\s+of\s+(\d+(?:\.\d+)?))",
    re.I,
)
_NO_NEG_RE = re.compile(r"\bno\s+negative\s+marking\b", re.I)


def _normalize_slug(raw: str) -> str:
    return re.sub(r"[\s_]+", "-", raw.strip()).lower()


def _extract_first_page_text(extraction: DispatchedResourceResult) -> str:
    """Safely extract first-page text from DispatchedResourceResult payload or fallback."""
    payload = extraction.payload or {}

    # HybridPDFExtractionResult -> docling_result / ocr_result
    docling = payload.get("docling_result")
    if isinstance(docling, dict):
        pages = docling.get("pages") or []
        if pages and isinstance(pages[0], dict) and (pages[0].get("text") or "").strip():
            return str(pages[0]["text"])
    ocr = payload.get("ocr_result")
    if isinstance(ocr, dict):
        pages = ocr.get("pages") or []
        if pages and isinstance(pages[0], dict) and (pages[0].get("extracted_text") or "").strip():
            return str(pages[0]["extracted_text"])

    # Direct PDFExtractionResult / OCRExtractionResult / WebsiteCollectionResult
    pages = payload.get("pages")
    if isinstance(pages, list) and pages and isinstance(pages[0], dict):
        p0 = pages[0]
        for key in ("text", "extracted_text", "markdown"):
            if (p0.get(key) or "").strip():
                return str(p0[key])

    return (extraction.extracted_text or "")[:3000]


def _scan_text_fields(text: str) -> dict[str, Any]:
    """Run deterministic regex extractors against a text block or filename."""
    found: dict[str, Any] = {}
    if not text:
        return found

    # Normalize underscores so regex word boundaries (\b) match snake_case filenames
    scan_target = text.replace("_", " ")

    for exam_name, category, pat in _EXAM_PATTERNS:
        if pat.search(scan_target):
            found["exam_name"] = exam_name
            found["exam_category"] = category
            break

    ym = _YEAR_RE.search(scan_target)
    if ym:
        found["year"] = int(ym.group(1))

    for stage_name, pat in _STAGE_PATTERNS:
        if pat.search(scan_target):
            found["exam_stage"] = stage_name
            break

    for pat in _SHIFT_PATTERNS:
        sm = pat.search(scan_target)
        if sm:
            val = _normalize_slug(sm.group(1))
            if val in {"s1", "s2", "s3"}:
                val = f"shift-{val[1]}"
            found["shift"] = val
            break

    for pat in _PAPER_CODE_PATTERNS:
        pm = pat.search(scan_target)
        if pm:
            raw_code = pm.group(1).strip()
            found["paper_code"] = raw_code if "/" in raw_code else _normalize_slug(raw_code).upper()
            break

    for subj_name, pat in _SUBJECT_PATTERNS:
        if pat.search(scan_target):
            found["subject"] = subj_name
            break

    return found


def _extract_marking_scheme(text: str) -> ExtractedMarkingScheme | None:
    if not text:
        return None
    pos_m = _POS_MARKS_RE.search(text)
    neg_m = _NEG_MARKS_RE.search(text)
    no_neg = _NO_NEG_RE.search(text)

    if not pos_m and not neg_m and not no_neg:
        return None

    pos_val: float | None = None
    if pos_m:
        raw_p = pos_m.group(1) or pos_m.group(2)
        if raw_p is not None:
            pos_val = float(raw_p)

    neg_val: float | None = None
    if no_neg:
        neg_val = 0.0
    elif neg_m:
        raw_n = neg_m.group(1) or neg_m.group(2) or neg_m.group(3)
        if raw_n is not None:
            neg_val = float(raw_n)

    snippets = [m.group(0).strip() for m in (pos_m, neg_m, no_neg) if m]
    return ExtractedMarkingScheme(
        positive_marks=pos_val,
        negative_marks=neg_val,
        raw_text="; ".join(snippets),
    )


class DeterministicMetadataExtractor:
    """Extracts exam/paper metadata deterministically from caller input, first page, and filename."""

    _TRACKED_FIELDS = (
        "exam_category",
        "exam_name",
        "exam_stage",
        "year",
        "shift",
        "paper_code",
        "subject",
    )

    def extract(
        self,
        extraction: DispatchedResourceResult,
        caller_metadata: TransformationMetadataInput | None = None,
        caller_overrides: dict[str, Any] | None = None,
    ) -> MetadataExtractionResult:
        """Identify metadata deterministically while respecting caller precedence and flagging conflicts."""
        explicit_caller: dict[str, Any] = {}
        if caller_metadata is not None:
            # Only fields explicitly passed by the caller (via model_fields_set) take caller precedence
            for field in self._TRACKED_FIELDS:
                if field in caller_metadata.model_fields_set:
                    val = getattr(caller_metadata, field)
                    if val is not None:
                        explicit_caller[field] = val

        if caller_overrides:
            for field, val in caller_overrides.items():
                if field in self._TRACKED_FIELDS and val is not None:
                    explicit_caller[field] = val

        first_page_text = _extract_first_page_text(extraction)
        full_text = extraction.extracted_text or first_page_text

        from_first_page = _scan_text_fields(first_page_text)
        from_filename = _scan_text_fields(extraction.original_source or "")
        from_headers = _scan_text_fields(full_text)

        resolved: dict[str, Any] = {}
        provenance: dict[str, MetadataFieldProvenance] = {}
        conflicts: list[MetadataConflict] = []
        uncertainty_flags: list[str] = []

        sources_ordered: list[tuple[MetadataFieldProvenance, dict[str, Any]]] = [
            ("caller", explicit_caller),
            ("first_page", from_first_page),
            ("filename", from_filename),
            ("document_headers", from_headers),
        ]

        for field in self._TRACKED_FIELDS:
            chosen_val: Any = None
            chosen_src: MetadataFieldProvenance = "unresolved"

            for src_name, src_dict in sources_ordered:
                val = src_dict.get(field)
                if val is None:
                    continue
                if chosen_val is None:
                    chosen_val = val
                    chosen_src = src_name
                elif val != chosen_val:
                    # Record conflict between filename and document (or caller vs detected)
                    msg = (
                        f"Conflicting '{field}': {chosen_src} has '{chosen_val}' "
                        f"but {src_name} has '{val}' (using {chosen_src})."
                    )
                    conflicts.append(
                        MetadataConflict(
                            field_name=field,
                            chosen_value=chosen_val,
                            chosen_source=chosen_src,
                            conflicting_value=val,
                            conflicting_source=src_name,
                            message=msg,
                        )
                    )
                    uncertainty_flags.append(msg)

            resolved[field] = chosen_val
            provenance[field] = chosen_src

        # Extract section headings & marking scheme from document text
        section_headings = list(
            dict.fromkeys(m.group(1).strip() for m in _SECTION_HEADING_RE.finditer(full_text))
        )
        marking_scheme = _extract_marking_scheme(first_page_text) or _extract_marking_scheme(full_text)

        # Flag missing core metadata without guessing
        for required_core in ("exam_name", "year", "subject"):
            if resolved.get(required_core) is None:
                uncertainty_flags.append(f"Could not deterministically identify '{required_core}'.")

        identified_count = sum(1 for f in self._TRACKED_FIELDS if resolved.get(f) is not None)
        confidence = round(identified_count / len(self._TRACKED_FIELDS), 2)

        # Build backward-compatible TransformationMetadataInput preserving S3 provenance
        base_meta = caller_metadata or TransformationMetadataInput()
        transformation_input = TransformationMetadataInput(
            exam_category=resolved["exam_category"] or base_meta.exam_category,
            exam_name=resolved["exam_name"] or base_meta.exam_name,
            exam_stage=resolved["exam_stage"],
            year=resolved["year"] or base_meta.year,
            shift=resolved["shift"],
            paper_code=resolved["paper_code"],
            subject=resolved["subject"] or base_meta.subject,
            language=base_meta.language,
            raw_file_id=base_meta.raw_file_id,
            s3_bucket=base_meta.s3_bucket,
            s3_key=base_meta.s3_key,
            s3_version_id=base_meta.s3_version_id,
            raw_sha256=base_meta.raw_sha256,
            extracted_json_file_id=base_meta.extracted_json_file_id,
        )

        return MetadataExtractionResult(
            exam_category=resolved["exam_category"],
            exam_name=resolved["exam_name"],
            exam_stage=resolved["exam_stage"],
            year=resolved["year"],
            shift=resolved["shift"],
            paper_code=resolved["paper_code"],
            subject=resolved["subject"],
            section_headings=section_headings,
            marking_scheme=marking_scheme,
            field_provenance=provenance,
            conflicts=conflicts,
            uncertainty_flags=list(dict.fromkeys(uncertainty_flags)),
            confidence_score=confidence,
            transformation_input=transformation_input,
        )
