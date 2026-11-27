"""Local predominantly-offline JEE Main PDF structured extractor (PyMuPDF + Regex + PaddleOCR + optional Ollama)."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from typing import Any
import uuid

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.dispatcher.schemas import DispatchedResourceResult
from app.ingestion.extraction.schemas import (
    DataExtractionResult,
    ExtractedMarkingScheme,
    MetadataExtractionResult,
)
from app.ingestion.llm import OllamaClient, get_ollama_client
from app.ingestion.parsers import (
    PaddleOCRParser,
    PyMuPDFDocumentResult,
    PyMuPDFImageItem,
    PyMuPDFPageResult,
    PyMuPDFParser,
    get_ocr_parser,
)
from app.ingestion.transformers import (
    SEPPSchemaValidator,
    TransformationMetadataInput,
    TransformationResult,
    ValidationFailureRecord,
    get_schema_validator,
)
from app.services.taxonomy_enrichment_service import TaxonomyEnrichmentService

logger = get_logger(__name__)

# Prevent PaddleX Hub network stall during local OCR inference
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

_CAREERS_Q_RE = re.compile(r"^\s*Q\.\s*(\d{1,3})\b(?:\s+(.*))?$", re.I)
_NTA_QNUM_RE = re.compile(
    r"^\s*(?:Question\s+Number\s*:\s*(\d{1,3})|Q\.\s*(\d{1,3})\b|Question\s+ID\s*:\s*(\d{4,}))",
    re.I,
)
_OPTION_HEADER_RE = re.compile(r"^\s*Option\s*([1-4A-D])\s*:\s*(.*)$", re.I)
_PAREN_OPTION_RE = re.compile(r"^\s*\(([A-D1-4])\)\s+(.+)$")
_CORRECT_ANSWER_HEADER_RE = re.compile(r"^\s*(?:Correct\s+Answer|Answer|Ans)\s*:\s*(.*)$", re.I)
_SOLUTION_HEADER_RE = re.compile(r"^\s*(?:Solution|Explanation|Sol)\s*:\s*(.*)$", re.I)

_SUBJECT_HEADER_RE = re.compile(
    r"^\s*(?:Section\s*:\s*|Topic\s+Name\s*:\s*)?(Physics|Chemistry|Mathematics|Maths)(?:\s*[-–]?\s*Section\s*[-–]?\s*[AB12])?\s*$",
    re.I,
)
_SHIFT_HEADER_RE = re.compile(
    r"^\s*(?:Online\s+)?(\d{1,2}(?:st|nd|rd|th)?\s+"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z'0-9\s,\-–]*?"
    r"(?:Shift\s*[-–]?\s*[12]|(?:1st|2nd)\s+shift|(?:Morning|Evening)\s+Shift))\s*$",
    re.I,
)
_TOC_LINE_RE = re.compile(r"Question\s+Paper\s+with\s+Solution\s+\d+\s*$", re.I)
_BOILERPLATE_LINE_RE = re.compile(
    r"^(?:www\.careers360\.com.*|Back\s+to\s+Index|CAREERS360|"
    r"Online\s+Question\s+Paper\s+PDF\s+Preview|https?://\S+|\d{1,3}/\d{1,3}|"
    r"NEET:\s*JHARKHAND\s+STATE\s+COUNSELLING)$",
    re.I,
)
_EXPLICIT_OPTION_IN_SOL_RE = re.compile(
    r"(?:the\s+correct\s+option\s+is|hence,?\s+the\s+answer\s+is\s+(?:the\s+)?option|"
    r"correct\s+answer\s+is\s+option|answer\s+is\s+option)\s*\(?([1-4A-D])\)?",
    re.I,
)
_EXPLICIT_NUMERIC_IN_SOL_RE = re.compile(
    r"(?:hence,?\s+the\s+answer\s+is)\s*\(?\s*([-+]?\d+(?:\.\d+)?)\s*\)?",
    re.I,
)
_ASSERTION_RE = re.compile(
    r"Assertion\s*\(?A\)?\s*[:\-]\s*(.+?)\s*Reason\s*\(?R\)?\s*[:\-]\s*(.+)",
    re.I | re.S,
)
_LATEX_OR_MATH_RE = re.compile(
    r"(\$[^$]+\$|\\[a-zA-Z]+|[∫∑√πθωλΔαβγ≤≥≠±×÷]|\^\{?[-0-9a-zA-Z]+\}?)"
)
_DIAGRAM_HINT_RE = re.compile(
    r"\b(?:shown\s+in\s+(?:the\s+)?(?:fig|figure|diagram|circuit|graph)|as\s+shown|diagram\s+below|graph\s+below)\b",
    re.I,
)
_NUMERICAL_STEM_CUE_RE = re.compile(
    r"(___+|\bequal\s+to\b|\bfind\s+(?:the\s+)?value\b|\bcalculate\b|\bnearest\s+integer\b|\?)",
    re.I,
)

_NUM_TO_LABEL = {"1": "A", "2": "B", "3": "C", "4": "D", "A": "A", "B": "B", "C": "C", "D": "D"}


def _clean_text(text: str) -> str:
    """Normalize whitespace and non-breaking spaces without losing newlines."""
    cleaned = text.replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    # Collapse consecutive blank lines
    out: list[str] = []
    prev_blank = False
    for ln in lines:
        if not ln:
            if not prev_blank and out:
                out.append("")
            prev_blank = True
        else:
            out.append(ln)
            prev_blank = False
    return "\n".join(out).strip()


def _norm_compare(text: str) -> str:
    return re.sub(r"[\s\xa0]+", "", text or "").lower()


def _normalize_subject(raw: str) -> str:
    s = raw.strip().lower()
    if s.startswith("phy"):
        return "Physics"
    if s.startswith("chem"):
        return "Chemistry"
    if s.startswith("math"):
        return "Mathematics"
    return raw.strip().title()


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-") or "shift-1"


def _normalize_shift_slug(header: str, exam_date: str | None = None, default_shift: str | None = None) -> str:
    low = header.lower()
    shift_no = (
        "shift-2"
        if re.search(r"2nd|shift\s*[-–]?\s*2\b|evening", low)
        else "shift-1"
    )
    m = re.search(
        r"(\d{1,2})(?:st|nd|rd|th)?[\s\-]*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)",
        low,
    )
    if m:
        day = m.group(1).zfill(2)
        mon = m.group(2)
        return f"{mon}-{day}_{shift_no}"
    if exam_date:
        return f"{exam_date}_{shift_no}"
    return default_shift or shift_no


@dataclass
class _QuestionAccumulator:
    """Collects lines and per-page coordinates across page breaks for a single question."""

    q_num: str
    subject: str
    shift_label: str
    start_page: int
    lines: list[tuple[int, str]] = field(default_factory=list)
    page_images: dict[int, list[PyMuPDFImageItem]] = field(default_factory=dict)
    extra_issues: list[str] = field(default_factory=list)


class LocalJEEExtractor:
    """Local PyMuPDF + Regex + PaddleOCR + Taxonomy structured extraction orchestrator."""

    def __init__(
        self,
        pymupdf_parser: PyMuPDFParser | None = None,
        ocr_parser: PaddleOCRParser | None = None,
        taxonomy_service: TaxonomyEnrichmentService | None = None,
        validator: SEPPSchemaValidator | None = None,
        ollama_client: OllamaClient | None = None,
        ocr_dpi: int | None = None,
    ) -> None:
        settings = get_settings()
        self.pymupdf = pymupdf_parser or PyMuPDFParser()
        self._ocr_parser = ocr_parser
        self.taxonomy = taxonomy_service or TaxonomyEnrichmentService(provider="local")
        self.validator = validator or get_schema_validator()
        self.ollama = ollama_client or get_ollama_client()
        self.ocr_dpi = ocr_dpi or settings.ocr_dpi
        self.ocr_enabled = settings.ocr_enabled

    def _get_ocr(self) -> PaddleOCRParser:
        if self._ocr_parser is None:
            self._ocr_parser = get_ocr_parser("en")
        return self._ocr_parser

    def extract_pdf(
        self,
        pdf_path: str | Path,
        manifest_entry: dict[str, Any] | None = None,
        *,
        use_ocr: bool = False,
        max_pages: int | None = None,
        max_ocr_pages: int | None = None,
    ) -> list[DataExtractionResult]:
        """Extract structured question bundles (one per logical shift/subject paper) from a PDF."""
        path = Path(pdf_path)
        entry = manifest_entry or {}
        year = int(entry.get("year") or self._infer_year_from_path(path))
        default_shift = str(entry.get("shift") or self._infer_shift_from_path(path))
        exam_date = entry.get("exam_date")
        subject_scope = list(entry.get("subject_scope") or [])
        default_subject = (
            _normalize_subject(str(subject_scope[0]))
            if len(subject_scope) == 1
            else self._infer_subject_from_path(path) or "Physics"
        )
        content_format = str(entry.get("content_format") or "")
        s3_bucket = get_settings().s3_bucket_name or "exam-prep-datalake-c259b675"
        rel_local_path = str(entry.get("local_path") or path.name)

        doc_res = self.pymupdf.parse_path(
            path,
            extract_images=True,
            max_pages=max_pages,
        )
        if doc_res.errors:
            return []

        if not content_format:
            cats = [p.category for p in doc_res.pages]
            if cats and cats.count("native_text") >= len(cats) / 2:
                content_format = "native_digital_text_questions"
            elif any(c == "nta_embedded_images" for c in cats):
                content_format = "official_nta_metadata_text_with_embedded_question_images"
            else:
                content_format = "scanned_image_pdf_requires_ocr"

        if content_format == "native_digital_text_questions":
            return self._extract_native_pdf_bundles(
                pdf_path=path,
                doc_res=doc_res,
                year=year,
                exam_date=exam_date,
                default_shift=default_shift,
                default_subject=default_subject,
                is_subject_wise=(entry.get("paper_category") == "subject_wise_native_text_paper_1"),
                is_session_bundle=(entry.get("paper_category") == "session_native_text_bundle_paper_1"),
                rel_local_path=rel_local_path,
                s3_bucket=s3_bucket,
                use_ocr_for_blank_images=use_ocr and self.ocr_enabled,
            )

        if not use_ocr or not self.ocr_enabled:
            return []

        return self._extract_ocr_pdf_bundles(
            pdf_path=path,
            doc_res=doc_res,
            year=year,
            exam_date=exam_date,
            default_shift=default_shift,
            default_subject=default_subject,
            rel_local_path=rel_local_path,
            s3_bucket=s3_bucket,
            content_format=content_format,
            max_ocr_pages=max_ocr_pages,
        )

    def _infer_year_from_path(self, path: Path) -> int:
        m = re.search(r"(202[0-9])", str(path))
        return int(m.group(1)) if m else 2024

    def _infer_shift_from_path(self, path: Path) -> str:
        s = str(path).lower()
        if "shift-2" in s or "2nd_shift" in s or "evening" in s:
            return "shift-2"
        return "shift-1"

    def _infer_subject_from_path(self, path: Path) -> str | None:
        s = str(path).lower()
        for subj in ("physics", "chemistry", "mathematics", "maths"):
            if subj in s:
                return _normalize_subject(subj)
        return None

    def _build_logical_metadata(
        self,
        *,
        pdf_sha256: str,
        filename: str,
        year: int,
        shift_slug: str,
        subject: str,
        rel_local_path: str,
        s3_bucket: str,
        page_count: int,
        is_single_paper_file: bool,
    ) -> MetadataExtractionResult:
        seed_suffix = "" if is_single_paper_file else f":{shift_slug}:{subject}"
        raw_file_id = str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:raw:{pdf_sha256}{seed_suffix}")
        )
        safe_shift = _slugify(shift_slug)
        if is_single_paper_file:
            # Match demo_verified_dataset s3_key pattern so existing demo papers append idempotently
            s3_key = f"raw/college_entrance/jee-main/{year}/{safe_shift}/{Path(rel_local_path).name}"
        else:
            stem = Path(rel_local_path).stem
            s3_key = f"raw/college_entrance/jee-main/{year}/{safe_shift}/{stem}_{subject.lower()}.pdf"

        t_in = TransformationMetadataInput(
            exam_category="college_entrance",
            exam_name="jee-main",
            exam_stage="paper-1",
            year=year,
            shift=shift_slug,
            paper_code=None,
            subject=subject,
            language="en",
            raw_file_id=raw_file_id,
            s3_bucket=s3_bucket,
            s3_key=s3_key,
            raw_sha256=pdf_sha256,
        )
        return MetadataExtractionResult(
            original_filename=filename,
            exam_name="jee-main",
            exam_category="college_entrance",
            exam_stage="paper-1",
            year=year,
            shift=shift_slug,
            subject=subject,
            language="en",
            marking_scheme=ExtractedMarkingScheme(positive_marks=4.0, negative_marks=1.0),
            page_count=page_count,
            transformation_input=t_in,
        )

    def _extract_native_pdf_bundles(
        self,
        *,
        pdf_path: Path,
        doc_res: PyMuPDFDocumentResult,
        year: int,
        exam_date: str | None,
        default_shift: str,
        default_subject: str,
        is_subject_wise: bool = False,
        is_session_bundle: bool = False,
        rel_local_path: str,
        s3_bucket: str,
        use_ocr_for_blank_images: bool,
    ) -> list[DataExtractionResult]:
        current_shift = (
            f"{exam_date}_{default_shift}"
            if exam_date and default_shift in {"shift-1", "shift-2"}
            else default_shift
        )
        current_subject = default_subject
        seen_subject_banner = not is_subject_wise
        session_cycle_idx = 0
        has_explicit_shift_banner = False
        accumulators: list[_QuestionAccumulator] = []
        current_acc: _QuestionAccumulator | None = None

        for page in doc_res.pages:
            raw_lines = page.sorted_text.splitlines()
            # Skip Table of Contents pages
            toc_hits = sum(1 for ln in raw_lines if _TOC_LINE_RE.search(ln))
            if toc_hits >= 2 or (page.page_number <= 2 and any("Contents" in ln for ln in raw_lines[:4]) and toc_hits >= 1):
                continue

            for raw_ln in raw_lines:
                ln = raw_ln.replace("\xa0", " ").strip()
                if not ln:
                    if current_acc is not None:
                        current_acc.lines.append((page.page_number, ""))
                    continue
                if _BOILERPLATE_LINE_RE.match(ln):
                    continue
                # Skip trailing standalone page number if short digits before anything inside block
                if re.fullmatch(r"\d{1,3}", ln) and current_acc is not None:
                    # Could be standalone numeric answer line! Keep it if previous non-blank was Correct Answer:
                    prev_nonblank = next((t for _, t in reversed(current_acc.lines) if t.strip()), "")
                    if not _CORRECT_ANSWER_HEADER_RE.match(prev_nonblank):
                        continue

                # Detect shift transition (before question or subject change)
                sh_m = _SHIFT_HEADER_RE.match(ln)
                if sh_m:
                    has_explicit_shift_banner = True
                    new_shift = _normalize_shift_slug(sh_m.group(1), exam_date=exam_date, default_shift=default_shift)
                    if new_shift != current_shift:
                        if current_acc is not None:
                            accumulators.append(current_acc)
                            current_acc = None
                        current_shift = new_shift
                    continue

                # Detect subject banner transition
                sub_m = _SUBJECT_HEADER_RE.match(ln)
                if sub_m:
                    new_subj = _normalize_subject(sub_m.group(1))
                    # Drop pre-banner spillover orphan (e.g. Q.30 of previous subject at top of page 1 of a Chemistry slice)
                    if not seen_subject_banner and new_subj == default_subject:
                        seen_subject_banner = True
                        if current_acc is not None and current_acc.q_num.isdigit() and int(current_acc.q_num) >= 20:
                            current_acc = None
                    if (
                        is_session_bundle
                        and not has_explicit_shift_banner
                        and new_subj == "Physics"
                        and current_subject in {"Chemistry", "Mathematics"}
                    ):
                        if current_acc is not None:
                            accumulators.append(current_acc)
                            current_acc = None
                        session_cycle_idx += 1
                        current_shift = f"{default_shift}-paper-{session_cycle_idx + 1}"
                        current_subject = new_subj
                        continue
                    if new_subj != current_subject:
                        if current_acc is not None:
                            accumulators.append(current_acc)
                            current_acc = None
                        current_subject = new_subj
                    continue

                # Detect question start (`Q. 1 ...`)
                q_m = _CAREERS_Q_RE.match(ln)
                if q_m:
                    if current_acc is not None:
                        accumulators.append(current_acc)
                    q_num = q_m.group(1).strip()
                    rest = (q_m.group(2) or "").strip()
                    current_acc = _QuestionAccumulator(
                        q_num=q_num,
                        subject=current_subject,
                        shift_label=current_shift,
                        start_page=page.page_number,
                    )
                    if page.images:
                        current_acc.page_images[page.page_number] = page.images
                    if rest:
                        current_acc.lines.append((page.page_number, rest))
                    continue

                if current_acc is not None:
                    if page.images and page.page_number not in current_acc.page_images:
                        current_acc.page_images[page.page_number] = page.images
                    current_acc.lines.append((page.page_number, ln))

        if current_acc is not None:
            accumulators.append(current_acc)

        # Group by logical (shift, subject) paper
        grouped: dict[tuple[str, str], list[_QuestionAccumulator]] = {}
        for acc in accumulators:
            grouped.setdefault((acc.shift_label, acc.subject), []).append(acc)

        is_single_paper = len(grouped) == 1
        bundles: list[DataExtractionResult] = []
        for (shift_lbl, subj), group_accs in grouped.items():
            meta_res = self._build_logical_metadata(
                pdf_sha256=doc_res.sha256,
                filename=pdf_path.name,
                year=year,
                shift_slug=shift_lbl,
                subject=subj,
                rel_local_path=rel_local_path,
                s3_bucket=s3_bucket,
                page_count=doc_res.page_count,
                is_single_paper_file=is_single_paper,
            )
            bundle = self._finalize_native_group(
                accs=group_accs,
                doc_res=doc_res,
                meta_res=meta_res,
                use_ocr_for_blank_images=use_ocr_for_blank_images,
            )
            if bundle.questions or bundle.rejected_items:
                bundles.append(bundle)

        return bundles

    def _finalize_native_group(
        self,
        *,
        accs: list[_QuestionAccumulator],
        doc_res: PyMuPDFDocumentResult,
        meta_res: MetadataExtractionResult,
        use_ocr_for_blank_images: bool,
    ) -> DataExtractionResult:
        t_in = meta_res.transformation_input
        questions: list[dict[str, Any]] = []
        rejected: list[ValidationFailureRecord] = []
        uncertainty: list[str] = []
        answer_entries: list[dict[str, Any]] = []
        seen_qnums: set[str] = set()

        for idx, acc in enumerate(accs):
            # Deduplicate duplicate question numbers within same paper group if repeated
            q_num = acc.q_num
            if q_num in seen_qnums:
                q_num = f"{acc.q_num}-p{acc.start_page}-{idx + 1}"
            seen_qnums.add(acc.q_num)

            q_dict = self._parse_native_accumulator(
                acc=acc,
                q_num=q_num,
                doc_res=doc_res,
                t_in=t_in,
                use_ocr_for_blank_images=use_ocr_for_blank_images,
            )
            if q_dict is None:
                continue

            # Taxonomy classification (Step 5)
            self._apply_local_taxonomy(q_dict, acc.subject)

            errs = self.validator.validate_question(q_dict)
            if errs:
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="question",
                        item_index=idx,
                        question_number=q_num,
                        errors=errs,
                        raw_item=q_dict,
                    )
                )
            else:
                questions.append(q_dict)
                ak_entry = self._to_answer_key_entry(q_dict)
                if ak_entry is not None:
                    answer_entries.append(ak_entry)
                for iss in q_dict.get("validation", {}).get("issues") or []:
                    if isinstance(iss, str):
                        uncertainty.append(f"Q{q_num}: {iss}")

        answer_keys: list[dict[str, Any]] = []
        if answer_entries:
            ak_id = str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:ak:{t_in.raw_file_id}:coaching")
            )
            ak_obj = {
                "schema_version": "1.0.0",
                "answer_key_id": ak_id,
                "exam_name": t_in.exam_name,
                "year": t_in.year,
                "paper_code": t_in.paper_code,
                "shift": t_in.shift,
                "key_type": "coaching_verified",
                "is_canonical": True,
                "published_date": None,
                "source_reference": {
                    "raw_file_id": t_in.raw_file_id,
                    "s3_bucket": t_in.s3_bucket,
                    "s3_key": t_in.s3_key,
                    "raw_sha256": t_in.raw_sha256,
                },
                "entries": answer_entries,
            }
            if not self.validator.validate_answer_key(ak_obj):
                answer_keys.append(ak_obj)

        tr_status = (
            "empty"
            if not questions and not rejected
            else ("error" if not questions and rejected else ("partial" if rejected else "success"))
        )
        tr_res = TransformationResult(
            original_source=doc_res.filename,
            questions=questions,
            shared_contexts=[],
            answer_keys=answer_keys,
            rejected_items=rejected,
            uncertainty_flags=list(dict.fromkeys(uncertainty)),
            agent_used=False,
            agent_available=False,
            status=tr_status,
            warnings=list(doc_res.warnings),
        )
        return DataExtractionResult(
            original_source=doc_res.filename,
            route_taken="pymupdf_local",
            metadata_result=meta_res,
            transformation_result=tr_res,
            questions=questions,
            shared_contexts=[],
            answer_keys=answer_keys,
            critic_verifications=[],
            rejected_items=rejected,
            uncertainty_flags=tr_res.uncertainty_flags,
            extraction_mode="local_pymupdf",
            status=tr_status,
            warnings=tr_res.warnings,
        )

    def _parse_native_accumulator(
        self,
        *,
        acc: _QuestionAccumulator,
        q_num: str,
        doc_res: PyMuPDFDocumentResult,
        t_in: TransformationMetadataInput,
        use_ocr_for_blank_images: bool,
    ) -> dict[str, Any] | None:
        raw_text = "\n".join(txt for _, txt in acc.lines)
        clean_full = _clean_text(raw_text)
        if not clean_full:
            return None

        # Parse structured sections line-by-line
        section = "stem"
        stem_lines: list[str] = []
        opt_lines: dict[str, list[str]] = {}
        ans_lines: list[str] = []
        sol_lines: list[str] = []
        current_opt: str | None = None

        for ln in clean_full.splitlines():
            sol_m = _SOLUTION_HEADER_RE.match(ln)
            if sol_m:
                section = "solution"
                if sol_m.group(1).strip():
                    sol_lines.append(sol_m.group(1).strip())
                continue

            if section != "solution":
                ans_m = _CORRECT_ANSWER_HEADER_RE.match(ln)
                if ans_m:
                    section = "answer"
                    if ans_m.group(1).strip():
                        ans_lines.append(ans_m.group(1).strip())
                    continue

                opt_m = _OPTION_HEADER_RE.match(ln)
                if opt_m:
                    section = "option"
                    current_opt = _NUM_TO_LABEL.get(opt_m.group(1).upper(), "A")
                    opt_lines.setdefault(current_opt, [])
                    if opt_m.group(2).strip():
                        opt_lines[current_opt].append(opt_m.group(2).strip())
                    continue

            if section == "stem":
                stem_lines.append(ln)
            elif section == "option" and current_opt is not None:
                opt_lines[current_opt].append(ln)
            elif section == "answer":
                ans_lines.append(ln)
            elif section == "solution":
                sol_lines.append(ln)

        stem = _clean_text("\n".join(stem_lines))
        solution_text = _clean_text("\n".join(sol_lines))
        ans_text = _clean_text("\n".join(ans_lines))

        # Check (A)..(D) inline options if explicit Option 1..4 headers absent
        if not opt_lines and stem_lines:
            paren_opts: dict[str, list[str]] = {}
            trimmed_stem: list[str] = []
            cur_p_opt: str | None = None
            for ln in stem_lines:
                pm = _PAREN_OPTION_RE.match(ln)
                if pm:
                    cur_p_opt = _NUM_TO_LABEL.get(pm.group(1).upper(), "A")
                    paren_opts.setdefault(cur_p_opt, []).append(pm.group(2).strip())
                elif cur_p_opt is not None and len(paren_opts) < 4:
                    paren_opts[cur_p_opt].append(ln)
                else:
                    trimmed_stem.append(ln)
            if len(paren_opts) >= 2:
                opt_lines = paren_opts
                stem = _clean_text("\n".join(trimmed_stem))

        # Selective image/xref inspection on pages belonging to this question
        issues: list[str] = list(acc.extra_issues)
        blank_opts = [lbl for lbl, lines in opt_lines.items() if not _clean_text("\n".join(lines))]
        matched_label_from_xref: str | None = None
        if acc.page_images and (blank_opts or not stem):
            matched_label_from_xref = self._match_answer_image_by_xref(
                acc=acc,
                doc_res=doc_res,
                opt_lines=opt_lines,
                use_ocr=use_ocr_for_blank_images,
            )

        options: list[dict[str, str]] = []
        if len(opt_lines) >= 2:
            for lbl in ("A", "B", "C", "D"):
                if lbl in opt_lines:
                    o_txt = _clean_text("\n".join(opt_lines[lbl]))
                    if not o_txt:
                        o_txt = f"[Formula/Diagram Option {lbl}]"
                        issues.append(f"Option {lbl} rendered as image formula/diagram.")
                    options.append({"label": lbl, "text": o_txt})

        # Fallback: optional local Ollama structuring for badly formatted blocks if enabled
        if (not stem or len(stem) < 12) and self.ollama.is_available():
            ollama_q = self._try_ollama_structure(clean_full)
            if ollama_q:
                stem = str(ollama_q.get("stem") or stem).strip()
                if ollama_q.get("options") and not options:
                    options = ollama_q["options"]

        if not stem or len(stem) < 10:
            return None

        # Question type & format_data detection
        format_data: dict[str, Any] | None = None
        ar_m = _ASSERTION_RE.search(stem)
        if ar_m and len(options) >= 2:
            q_type = "assertion_reason"
            format_data = {
                "assertion": ar_m.group(1).strip(),
                "reason": ar_m.group(2).strip(),
            }
        elif len(options) >= 2:
            q_type = "mcq_single"
        else:
            # Guard against treating random stray text without numerical cues as a numerical question
            if not ans_text and not _NUMERICAL_STEM_CUE_RE.search(stem):
                return None
            q_type = "numerical"

        # Deterministic answer resolution (Step 4: never guess!)
        answer_obj: dict[str, Any] = {"is_dropped": False}
        has_resolved_answer = False

        if q_type != "numerical":
            resolved_labels: list[str] = []
            # 1. Explicit option mention in solution ("The correct option is (3)")
            sol_opt_m = _EXPLICIT_OPTION_IN_SOL_RE.search(solution_text)
            if sol_opt_m:
                resolved_labels = [_NUM_TO_LABEL[sol_opt_m.group(1).upper()]]
            # 2. Exact image xref/sha256 match between Correct Answer and unique Option
            elif matched_label_from_xref:
                resolved_labels = [matched_label_from_xref]
            # 3. Exact normalized text match between Correct Answer and unique Option
            elif ans_text and ans_text not in {"-", "--"}:
                norm_ans = _norm_compare(ans_text)
                exact_hits = [
                    o["label"]
                    for o in options
                    if not o["text"].startswith("[Formula/Diagram") and _norm_compare(o["text"]) == norm_ans
                ]
                if len(exact_hits) == 1:
                    resolved_labels = exact_hits
                elif re.fullmatch(r"(?:option\s*)?\(?([1-4A-D])\)?", ans_text.strip(), re.I):
                    lbl_m = re.fullmatch(r"(?:option\s*)?\(?([1-4A-D])\)?", ans_text.strip(), re.I)
                    if lbl_m:
                        resolved_labels = [_NUM_TO_LABEL[lbl_m.group(1).upper()]]

            if resolved_labels:
                answer_obj["correct_option_labels"] = resolved_labels
                has_resolved_answer = True
            else:
                issues.append("Official MCQ answer could not be deterministically matched.")
        else:
            num_val = self._parse_numerical_answer(ans_text, solution_text)
            answer_obj["numerical"] = {
                "exact_value": num_val,
                "min_value": num_val,
                "max_value": num_val,
                "unit": None,
            }
            if num_val is not None:
                has_resolved_answer = True
            else:
                issues.append("Numerical answer missing or ambiguous in source.")

        if _DIAGRAM_HINT_RE.search(stem):
            issues.append("Question references an embedded diagram/figure.")

        if acc.page_images and any("rendered as image" in i for i in issues):
            val_status = "unverified"
            conf = 0.65
        elif has_resolved_answer and not issues:
            val_status = "auto_validated"
            conf = 0.88
        else:
            val_status = "unverified"
            conf = 0.72 if has_resolved_answer else 0.55

        has_latex = bool(_LATEX_OR_MATH_RE.search(stem)) or any(
            bool(_LATEX_OR_MATH_RE.search(o["text"])) for o in options
        )
        pos_marks = 4.0
        neg_marks = 0.0 if q_type == "numerical" else 1.0

        q_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"sepp:q:{t_in.raw_file_id}:{acc.subject}:{q_num}:{stem[:80]}",
            )
        )

        q_obj: dict[str, Any] = {
            "schema_version": "1.0.0",
            "question_id": q_id,
            "context_id": None,
            "exam_context": {
                "exam_category": t_in.exam_category,
                "exam_name": t_in.exam_name,
                "exam_stage": t_in.exam_stage,
                "year": t_in.year,
                "shift": t_in.shift,
                "paper_code": t_in.paper_code,
                "section_name": f"{acc.subject} {'Section B' if q_type == 'numerical' else 'Section A'}",
                "question_number": q_num,
                "internal_choice_group": None,
            },
            "taxonomy": {
                "subject": acc.subject,
                "chapter": None,
                "micro_concepts": ["unclassified"],
            },
            "question_type": q_type,
            "language": t_in.language,
            "content": {
                "stem": stem,
                "has_latex": has_latex,
            },
            "answer": answer_obj,
            "metadata": {
                "difficulty": "medium",
                "blooms_level": "apply" if q_type == "numerical" else "understand",
                "marking_scheme": {
                    "positive_marks": pos_marks,
                    "negative_marks": neg_marks,
                },
            },
            "source_reference": {
                "raw_file_id": t_in.raw_file_id,
                "s3_bucket": t_in.s3_bucket,
                "s3_key": t_in.s3_key,
                "raw_sha256": t_in.raw_sha256,
                "page_number": acc.start_page,
            },
            "validation": {
                "status": val_status,
                "confidence_score": conf,
                "issues": list(dict.fromkeys(issues)),
            },
        }
        if options:
            q_obj["options"] = options
        if format_data:
            q_obj["format_data"] = format_data
        if solution_text:
            q_obj["explanation"] = {
                "solution_markdown": solution_text,
                "shortcut_method": None,
                "provenance": "subject_expert",
            }
        return q_obj

    def _parse_numerical_answer(self, ans_text: str, solution_text: str) -> float | None:
        if ans_text and ans_text.strip() not in {"-", "--", "N/A", "none", ""}:
            cleaned = ans_text.strip()
            # Only accept clean single numerical string / simple value
            if re.fullmatch(r"[-+]?\d+(?:\.\d+)?", cleaned):
                return float(cleaned)
            nums = re.findall(r"^[-+]?\d+(?:\.\d+)?(?=\s*(?:cm|m|s|kg|g|mol|%|eV|J|V|A|Ω|Hz|rad|deg|$))", cleaned, re.I)
            if nums:
                return float(nums[0])
        sol_m = _EXPLICIT_NUMERIC_IN_SOL_RE.search(solution_text or "")
        if sol_m:
            return float(sol_m.group(1))
        return None

    def _match_answer_image_by_xref(
        self,
        *,
        acc: _QuestionAccumulator,
        doc_res: PyMuPDFDocumentResult,
        opt_lines: dict[str, list[str]],
        use_ocr: bool,
    ) -> str | None:
        """Map spatial image slots under Option 1..4 / Correct Answer to exact xref/sha256 and optional OCR."""
        page_lookup = {p.page_number: p for p in doc_res.pages}
        slot_bboxes: list[tuple[int, str, float]] = []
        for pno, imgs in acc.page_images.items():
            page = page_lookup.get(pno)
            if not page:
                continue
            for blk in page.blocks:
                txt = blk.text.strip()
                om = _OPTION_HEADER_RE.match(txt)
                if om:
                    slot_bboxes.append((pno, _NUM_TO_LABEL[om.group(1).upper()], blk.y0))
                elif _CORRECT_ANSWER_HEADER_RE.match(txt):
                    slot_bboxes.append((pno, "ANSWER", blk.y0))
                elif _SOLUTION_HEADER_RE.match(txt):
                    slot_bboxes.append((pno, "SOLUTION", blk.y0))
        if not slot_bboxes:
            return None

        slot_bboxes.sort(key=lambda item: (item[0], item[2]))
        opt_imgs: dict[str, list[PyMuPDFImageItem]] = {}
        ans_imgs: list[PyMuPDFImageItem] = []

        for idx, (pno, role, y_start) in enumerate(slot_bboxes):
            next_y = (
                slot_bboxes[idx + 1][2]
                if idx + 1 < len(slot_bboxes) and slot_bboxes[idx + 1][0] == pno
                else 1e9
            )
            page = page_lookup.get(pno)
            if not page:
                continue
            matching_imgs = [
                im
                for im in page.images
                if (y_start - 4.0) <= im.y0 < next_y and im.height <= 120
            ]
            if role in {"A", "B", "C", "D"}:
                opt_imgs.setdefault(role, []).extend(matching_imgs)
            elif role == "ANSWER":
                ans_imgs.extend(matching_imgs)

        if use_ocr:
            ocr = self._get_ocr()
            for lbl in ("A", "B", "C", "D"):
                if lbl in opt_lines and not _clean_text("\n".join(opt_lines[lbl])) and opt_imgs.get(lbl):
                    ocr_parts: list[str] = []
                    for im in opt_imgs[lbl]:
                        res = ocr.ocr_image_bytes(im.image_bytes, filename=f"q_{acc.q_num}_{lbl}.{im.ext}")
                        if res.extracted_text.strip():
                            ocr_parts.append(res.extracted_text.strip())
                    if ocr_parts:
                        opt_lines[lbl] = [" ".join(ocr_parts)]

        if ans_imgs:
            ans_keys = {(im.xref, im.sha256) for im in ans_imgs}
            matched_lbls = [
                lbl
                for lbl, imgs in opt_imgs.items()
                if any((im.xref, im.sha256) in ans_keys or im.sha256 in {k[1] for k in ans_keys} for im in imgs)
            ]
            if len(matched_lbls) == 1:
                return matched_lbls[0]
        return None

    def _apply_local_taxonomy(self, question: dict[str, Any], subject: str) -> None:
        """Classify using canonical local TaxonomyEnrichmentService or tag pending_classification."""
        prop = self.taxonomy.classify_question_dict(question, subject_name=subject)
        if prop.status in {"proposed", "applied"} and prop.proposed_chapter:
            question["taxonomy"] = {
                "subject": subject,
                "chapter": prop.proposed_chapter,
                "micro_concepts": prop.proposed_micro_concepts or ["unclassified"],
            }
        else:
            question["taxonomy"] = {
                "subject": subject,
                "chapter": None,
                "micro_concepts": ["unclassified"],
            }
            issues = question["validation"].setdefault("issues", [])
            issues.append(f"pending_classification: {prop.reasoning}")

    def _to_answer_key_entry(self, q_dict: dict[str, Any]) -> dict[str, Any] | None:
        ans = q_dict.get("answer") or {}
        q_num = str(q_dict.get("exam_context", {}).get("question_number") or "").strip()
        if not q_num:
            return None
        labels = ans.get("correct_option_labels")
        num = ans.get("numerical")
        has_num = isinstance(num, dict) and num.get("exact_value") is not None
        if not labels and not has_num:
            return None
        return {
            "question_id": q_dict.get("question_id"),
            "question_number": q_num,
            "is_dropped": bool(ans.get("is_dropped", False)),
            "correct_option_labels": labels if labels else [],
            "numerical_answer": (
                {
                    "exact_value": num["exact_value"],
                    "min_value": num.get("min_value", num["exact_value"]),
                    "max_value": num.get("max_value", num["exact_value"]),
                }
                if has_num
                else None
            ),
            "remarks": None,
        }

    def _try_ollama_structure(self, raw_text: str) -> dict[str, Any] | None:
        prompt = (
            "Structure this raw JEE question block into JSON with keys: "
            "'stem' (string) and 'options' (list of {'label':'A'|'B'|'C'|'D', 'text':str}). "
            "Do NOT guess missing answers.\n\n"
            f"{raw_text[:2000]}"
        )
        res = self.ollama.generate_json(prompt)
        if not isinstance(res, dict) or not res.get("stem"):
            return None
        opts = res.get("options")
        valid_opts = [
            {"label": str(o.get("label", "")).upper(), "text": str(o.get("text", ""))}
            for o in (opts if isinstance(opts, list) else [])
            if isinstance(o, dict) and str(o.get("label", "")).upper() in {"A", "B", "C", "D"}
        ]
        return {"stem": str(res["stem"]), "options": valid_opts}

    def _extract_ocr_pdf_bundles(
        self,
        *,
        pdf_path: Path,
        doc_res: PyMuPDFDocumentResult,
        year: int,
        exam_date: str | None,
        default_shift: str,
        default_subject: str,
        rel_local_path: str,
        s3_bucket: str,
        content_format: str,
        max_ocr_pages: int | None,
    ) -> list[DataExtractionResult]:
        """Extract NTA embedded-image or scanned PDF pages with PaddleOCR (always kept unverified)."""
        ocr = self._get_ocr()
        shift_slug = (
            f"{exam_date}_{default_shift}"
            if exam_date and default_shift in {"shift-1", "shift-2"}
            else default_shift
        )

        # Group OCR items per subject detected from NTA Section headers or OCR text
        grouped_questions: dict[str, list[dict[str, Any]]] = {}
        current_subject = default_subject
        processed_ocr_pages = 0

        for page in doc_res.pages:
            if max_ocr_pages is not None and processed_ocr_pages >= max_ocr_pages:
                break

            page_txt = page.sorted_text
            page_hdr = re.split(
                r"(?:^|\n)\s*(?:Question\s+Number\s*:|Q\s*[:\.]\s*\d+|Question\s+ID\s*:)",
                page_txt,
                maxsplit=1,
                flags=re.I,
            )[0]
            sec_m = re.search(
                r"(?:Section\s*:|Topic\s+Name\s*:|^)\s*(Physics|Chemistry|Mathematics)\b",
                page_hdr,
                re.I | re.M,
            )
            if sec_m:
                current_subject = _normalize_subject(sec_m.group(1))

            # Skip title-only cover/summary pages without question markers
            if (
                page.category == "native_text"
                and not page.images
                and not re.search(
                    r"(?:Question\s+Number\s*:|Q\s*[:\.]\s*\d+|ItemCode\s*:|Question\s+ID\s*:)",
                    page_txt,
                    re.I,
                )
            ):
                continue

            if page.category == "nta_embedded_images":
                processed_ocr_pages += 1
                extracted_page_qs = self._extract_nta_page_via_ocr(
                    pdf_path=pdf_path,
                    page=page,
                    ocr=ocr,
                    default_subject=current_subject,
                    year=year,
                    shift_slug=shift_slug,
                    doc_res=doc_res,
                    s3_bucket=s3_bucket,
                    rel_local_path=rel_local_path,
                )
                for subj, q_obj in extracted_page_qs:
                    current_subject = subj
                    grouped_questions.setdefault(subj, []).append(q_obj)
            elif page.category == "needs_ocr" or (page.images and len(page_txt.strip()) < 800):
                png_bytes = self.pymupdf.render_page_png(pdf_path, page.page_number, dpi=self.ocr_dpi)
                if not png_bytes:
                    continue
                processed_ocr_pages += 1
                ocr_res = ocr.ocr_image_bytes(
                    png_bytes, filename=f"{pdf_path.stem}_p{page.page_number}.png", page_number=page.page_number
                )
                if not ocr_res.extracted_text.strip():
                    continue
                ocr_hdr = re.split(
                    r"(?:^|\n)\s*(?:Question\s+Number\s*:|Q\s*[:\.]\s*\d+|Question\s+ID\s*:)",
                    ocr_res.extracted_text,
                    maxsplit=1,
                    flags=re.I,
                )[0]
                ocr_subj_m = re.search(
                    r"^(?:\d+[\.\s]*)?(?:Section\s*:|Topic\s+Name\s*:)?\s*(Physics|Chemistry|Mathematics)\b",
                    ocr_hdr,
                    re.I | re.M,
                )
                if ocr_subj_m:
                    current_subject = _normalize_subject(ocr_subj_m.group(1))
                parsed_scanned = self._segment_scanned_page_text(
                    ocr_text=ocr_res.extracted_text,
                    page_number=page.page_number,
                    subject=current_subject,
                    year=year,
                    shift_slug=shift_slug,
                    doc_res=doc_res,
                    s3_bucket=s3_bucket,
                    rel_local_path=rel_local_path,
                    source_hint="scanned_pdf",
                )
                for subj, q_obj in parsed_scanned:
                    current_subject = subj
                    grouped_questions.setdefault(subj, []).append(q_obj)

        bundles: list[DataExtractionResult] = []
        is_single = len(grouped_questions) == 1
        for subj, qs in grouped_questions.items():
            meta_res = self._build_logical_metadata(
                pdf_sha256=doc_res.sha256,
                filename=pdf_path.name,
                year=year,
                shift_slug=shift_slug,
                subject=subj,
                rel_local_path=rel_local_path,
                s3_bucket=s3_bucket,
                page_count=doc_res.page_count,
                is_single_paper_file=is_single,
            )
            t_in = meta_res.transformation_input
            valid_qs: list[dict[str, Any]] = []
            rejected: list[ValidationFailureRecord] = []
            for idx, q_obj in enumerate(qs):
                # Re-anchor source_reference to this subject's logical metadata
                q_obj["source_reference"]["raw_file_id"] = t_in.raw_file_id
                q_obj["source_reference"]["s3_key"] = t_in.s3_key
                self._apply_local_taxonomy(q_obj, subj)
                # Step 8 rule: NEVER mark OCR-extracted questions verified automatically
                q_obj["validation"]["status"] = "unverified"
                errs = self.validator.validate_question(q_obj)
                if errs:
                    rejected.append(
                        ValidationFailureRecord(
                            item_kind="question",
                            item_index=idx,
                            question_number=str(q_obj.get("exam_context", {}).get("question_number") or ""),
                            errors=errs,
                            raw_item=q_obj,
                        )
                    )
                else:
                    valid_qs.append(q_obj)
            if not valid_qs and not rejected:
                continue
            status = "partial" if rejected else "success"
            tr_res = TransformationResult(
                original_source=doc_res.filename,
                questions=valid_qs,
                shared_contexts=[],
                answer_keys=[],
                rejected_items=rejected,
                agent_used=False,
                agent_available=False,
                status=status,
            )
            bundles.append(
                DataExtractionResult(
                    original_source=doc_res.filename,
                    route_taken="paddleocr_pdf",
                    metadata_result=meta_res,
                    transformation_result=tr_res,
                    questions=valid_qs,
                    shared_contexts=[],
                    answer_keys=[],
                    critic_verifications=[],
                    rejected_items=rejected,
                    extraction_mode="local_paddleocr",
                    status=status,
                )
            )
        return bundles

    def _extract_nta_page_via_ocr(
        self,
        *,
        page: PyMuPDFPageResult,
        ocr: PaddleOCRParser,
        default_subject: str,
        year: int,
        shift_slug: str,
        doc_res: PyMuPDFDocumentResult,
        s3_bucket: str,
        rel_local_path: str,
        pdf_path: Path | None = None,
    ) -> list[tuple[str, dict[str, Any]]]:
        """OCR an NTA embedded-image page in a single page render pass and parse questions."""
        if pdf_path is not None:
            png_bytes = self.pymupdf.render_page_png(pdf_path, page.page_number, dpi=self.ocr_dpi)
            if png_bytes:
                ocr_res = ocr.ocr_image_bytes(
                    png_bytes,
                    filename=f"{pdf_path.stem}_nta_p{page.page_number}.png",
                    page_number=page.page_number,
                )
                if ocr_res.extracted_text.strip():
                    parsed = self._segment_scanned_page_text(
                        ocr_text=ocr_res.extracted_text,
                        page_number=page.page_number,
                        subject=default_subject,
                        year=year,
                        shift_slug=shift_slug,
                        doc_res=doc_res,
                        s3_bucket=s3_bucket,
                        rel_local_path=rel_local_path,
                        source_hint="nta_embedded_image",
                        metadata_text_hint=page.sorted_text,
                    )
                    if parsed:
                        return parsed

        # Fallback: group NTA text anchors with vertically aligned embedded images
        anchors: list[tuple[float, str, str, str]] = []
        cur_subj = default_subject
        for blk in page.blocks:
            txt = blk.text.strip()
            sm = re.search(r"(?:Section\s*:|Topic\s+Name\s*:)?\s*(Physics|Chemistry|Mathematics)\b", txt, re.I)
            if sm:
                cur_subj = _normalize_subject(sm.group(1))
            qm = re.search(
                r"(?:Question\s+Number\s*:\s*(\d{1,3})|\bQ\s*[:\.]\s*(\d{1,3})\b|Question\s+ID\s*:\s*(\d{4,})|ItemCode\s*:\s*(\d{2,}))",
                txt,
                re.I,
            )
            if qm:
                q_id_str = (qm.group(1) or qm.group(2) or qm.group(3) or qm.group(4)).strip()
                qt = "numerical" if re.search(r"Question\s+Type\s*:\s*SA\b|Numeric|Section\s*B", txt, re.I) else "mcq_single"
                if not anchors or abs(blk.y0 - anchors[-1][0]) > 25.0:
                    anchors.append((blk.y0, q_id_str, qt, cur_subj))

        if not anchors:
            return []

        results: list[tuple[str, dict[str, Any]]] = []
        raw_fid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:raw:{doc_res.sha256}:{shift_slug}:{default_subject}"))
        for idx, (y0, q_num, q_type_hint, subj) in enumerate(anchors):
            next_y = anchors[idx + 1][0] if idx + 1 < len(anchors) else 1e9
            region_imgs = [im for im in page.images if (y0 - 20.0) <= im.y0 < (next_y - 10.0)]
            if not region_imgs:
                continue

            stem_img = max(region_imgs[:2], key=lambda im: im.width * im.height)
            stem_ocr = ocr.ocr_image_bytes(
                stem_img.image_bytes, filename=f"p{page.page_number}_q{q_num}_stem.{stem_img.ext}"
            )
            stem_txt = _clean_text(stem_ocr.extracted_text)
            if not stem_txt or len(stem_txt) < 8:
                continue

            opt_imgs = [im for im in region_imgs if im.y0 > stem_img.y0 and im.xref != stem_img.xref][:4]
            options: list[dict[str, str]] = []
            if q_type_hint != "numerical" and len(opt_imgs) >= 2:
                for o_idx, o_img in enumerate(opt_imgs):
                    lbl = ("A", "B", "C", "D")[o_idx]
                    o_res = ocr.ocr_image_bytes(
                        o_img.image_bytes, filename=f"p{page.page_number}_q{q_num}_{lbl}.{o_img.ext}"
                    )
                    o_txt = _clean_text(o_res.extracted_text) or f"[Image Option {lbl}]"
                    options.append({"label": lbl, "text": o_txt})

            q_type = "mcq_single" if len(options) >= 2 else "numerical"
            ans_obj: dict[str, Any] = {"is_dropped": False}
            if q_type == "numerical":
                ans_obj["numerical"] = {"exact_value": None, "min_value": None, "max_value": None, "unit": None}

            q_id = str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:ocr:{doc_res.sha256}:{subj}:{q_num}:{page.page_number}")
            )
            q_obj: dict[str, Any] = {
                "schema_version": "1.0.0",
                "question_id": q_id,
                "context_id": None,
                "exam_context": {
                    "exam_category": "college_entrance",
                    "exam_name": "jee-main",
                    "exam_stage": "paper-1",
                    "year": year,
                    "shift": shift_slug,
                    "paper_code": None,
                    "section_name": f"{subj} {'Section B' if q_type == 'numerical' else 'Section A'}",
                    "question_number": str(q_num),
                    "internal_choice_group": None,
                },
                "taxonomy": {"subject": subj, "chapter": None, "micro_concepts": ["unclassified"]},
                "question_type": q_type,
                "language": "en",
                "content": {"stem": stem_txt, "has_latex": bool(_LATEX_OR_MATH_RE.search(stem_txt))},
                "answer": ans_obj,
                "metadata": {
                    "difficulty": "medium",
                    "blooms_level": "understand",
                    "marking_scheme": {"positive_marks": 4.0, "negative_marks": 0.0 if q_type == "numerical" else 1.0},
                },
                "source_reference": {
                    "raw_file_id": raw_fid,
                    "s3_bucket": s3_bucket,
                    "s3_key": f"raw/college_entrance/jee-main/{year}/{_slugify(shift_slug)}/{Path(rel_local_path).name}",
                    "raw_sha256": doc_res.sha256,
                    "page_number": page.page_number,
                },
                "validation": {
                    "status": "unverified",
                    "confidence_score": 0.6,
                    "issues": ["OCR-extracted from embedded NTA image; official answer key not present in source PDF."],
                },
            }
            if options:
                q_obj["options"] = options
            results.append((subj, q_obj))
        return results

    def _segment_scanned_page_text(
        self,
        *,
        ocr_text: str,
        page_number: int,
        subject: str,
        year: int,
        shift_slug: str,
        doc_res: PyMuPDFDocumentResult,
        s3_bucket: str,
        rel_local_path: str,
        source_hint: str = "scanned_pdf",
        metadata_text_hint: str = "",
    ) -> list[tuple[str, dict[str, Any]]]:
        """Parse questions from full-page PaddleOCR text (TCS iON, NTA response sheets, and Q.N scans)."""
        # Prefer explicit NTA / JEE question markers; avoid splitting on '1. / 2.' inside Options blocks
        explicit_splits = list(
            re.finditer(
                r"(?:^|\n)\s*(?:Question\s+Number\s*:\s*(\d{1,3})|Q\s*[:\.]\s*(\d{1,3})|Question\s+ID\s*:\s*(\d{4,12}))\b",
                ocr_text,
                re.I,
            )
        )
        segments: list[tuple[str, str, str, str]] = []  # (q_num, block_subject, q_type_hint, body_text)
        current_subj = subject
        hint_hdr = re.split(
            r"(?:^|\n)\s*(?:Question\s+Number\s*:|Q\s*[:\.]\s*\d+|Question\s+ID\s*:)",
            metadata_text_hint or "",
            maxsplit=1,
            flags=re.I,
        )[0]
        hint_sec = re.search(
            r"(?:Section\s*:|Topic\s+Name\s*:)\s*(Physics|Chemistry|Mathematics)\b",
            hint_hdr,
            re.I,
        )
        if hint_sec:
            current_subj = _normalize_subject(hint_sec.group(1))

        if explicit_splits:
            # Handle orphan leading question carried over from top of page before first 'Question Number : N'
            leading = ocr_text[:explicit_splits[0].start()].strip()
            if len(leading) >= 25 and (
                re.search(r"\bOptions\s*:", leading, re.I)
                and (re.search(r"\b\d{6,12}\b", leading) or re.search(r"(?:^|\n)\s*\(?[1-4A-D][\)\.]\s+", leading))
            ):
                first_n = next((g for g in explicit_splits[0].groups() if g), None)
                lead_num = (
                    str(int(first_n) - 1)
                    if first_n and first_n.isdigit() and int(first_n) > 1 and len(first_n) <= 3
                    else f"p{page_number}_pre"
                )
                segments.append((lead_num, current_subj, "mcq_single", leading))

            for idx, m in enumerate(explicit_splits):
                q_num = (m.group(1) or m.group(2) or m.group(3) or f"{page_number}-{idx+1}").strip()
                end = explicit_splits[idx + 1].start() if idx + 1 < len(explicit_splits) else len(ocr_text)
                raw_chunk = ocr_text[m.start():end]
                sec_m = re.search(
                    r"(?:Section\s*:|Topic\s+Name\s*:)\s*(Physics|Chemistry|Mathematics)\b",
                    raw_chunk,
                    re.I,
                )
                if sec_m:
                    current_subj = _normalize_subject(sec_m.group(1))
                qt = (
                    "numerical"
                    if re.search(r"Question\s+Type\s*:\s*SA\b|Section\s*B\b", raw_chunk, re.I)
                    else "mcq_single"
                )
                segments.append((q_num, current_subj, qt, raw_chunk))
        else:
            num_splits = list(re.finditer(r"(?:^|\n)\s*(\d{1,3})\.\s+(?=\S{3,})", ocr_text))
            if not num_splits:
                return []
            for idx, m in enumerate(num_splits):
                q_num = (m.group(1) or f"{page_number}-{idx+1}").strip()
                end = num_splits[idx + 1].start() if idx + 1 < len(num_splits) else len(ocr_text)
                segments.append((q_num, current_subj, "mcq_single", ocr_text[m.end():end]))

        raw_fid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:raw:{doc_res.sha256}:{shift_slug}:{current_subj}"))
        out: list[tuple[str, dict[str, Any]]] = []
        meta_line_re = re.compile(
            r"^(?:Question\s+Number\s*:.*|Question\s+Id\s*:.*|Question\s+Type\s*:.*|"
            r"Option\s+Shuffling\s*:.*|(?:Is\s+)?Question\s+Mandatory\s*:.*|"
            r"Correct\s+Marks\s*:.*|Topic\s+Name\s*:.*|ItemCode\s*:.*|"
            r"Answer\s+Given\s+By\s+Candidate\s*:.*|Status\s*:.*|Chosen\s+Option\s*:.*|"
            r"Sub-?Section\s*:.*|Mandatory\s+or\s+Optional\s*:.*|"
            r"Mark\s+As\s+Answered.*|Section\s+Marks\s*:.*|Section\s+type\s*:.*|"
            r"Number\s+of\s+Questions.*|Q\s*[:\.]\s*\d+\s*)$",
            re.I | re.M,
        )

        for idx, (q_num, seg_subj, q_type_hint, raw_chunk) in enumerate(segments):
            cleaned_chunk = meta_line_re.sub("", raw_chunk)
            cleaned_chunk = re.sub(
                r"Question\s+Number\s*:\s*\d+[^\n]*|Question\s+Id\s*:\s*\d+[^\n]*|Wrong\s+Marks\s*:\s*\d[^\n]*",
                "",
                cleaned_chunk,
                flags=re.I,
            )
            cleaned_chunk = _clean_text(cleaned_chunk)
            if len(cleaned_chunk) < 12:
                continue

            options: list[dict[str, str]] = []
            stem = cleaned_chunk

            # Check TCS iON / NTA 'Options :' or 'Options' section first
            opts_hdr = re.search(r"(?:^|\n)\s*Options\s*:?\s*\n", cleaned_chunk, re.I)
            if opts_hdr:
                stem = _clean_text(re.sub(r"^\s*Question\s*:\s*", "", cleaned_chunk[:opts_hdr.start()], flags=re.I))
                opts_body = cleaned_chunk[opts_hdr.end():]
                # Variant 1: Option IDs (6-12 digits) separate each option text (before or after)
                id_tokens = list(re.finditer(r"(?:^|\s)\d{6,12}\.?(?=\s|$)", opts_body))
                if len(id_tokens) >= 2:
                    raw_parts = [p.strip(" \t\n\r.") for p in re.split(r"(?:^|\s)\d{6,12}\.?(?=\s|$)", opts_body)]
                    raw_parts = [p for p in raw_parts if p and not re.fullmatch(r"[\d\.]+", p)]
                    for o_idx, opt_txt in enumerate(raw_parts[:4]):
                        lbl = ("A", "B", "C", "D")[o_idx]
                        options.append({"label": lbl, "text": opt_txt})
                if len(options) < 2:
                    # Variant 2: Numbered / lettered options after 'Options' (e.g. '1. ... 2. ...' or 'A. ...')
                    m_opts = list(re.finditer(r"(?:^|\n)\s*\(?([1-4A-D])[\)\.]\s+([^\n]+)", opts_body))
                    seen_lbls: set[str] = set()
                    for om in m_opts[:4]:
                        lbl = _NUM_TO_LABEL.get(om.group(1).upper(), "A")
                        if lbl not in seen_lbls:
                            seen_lbls.add(lbl)
                            options.append({"label": lbl, "text": om.group(2).strip()})
            else:
                # Standard '(1)..(4)' / '(A)..(D)' or NTA 'Question: ... A ... B ... C ... D ...'
                opt_matches = list(re.finditer(r"(?:^|\n)\s*\(?([1-4A-D])[\)\.]\s+([^\n]+)", cleaned_chunk))
                if len(opt_matches) >= 2:
                    stem = _clean_text(re.sub(r"^\s*Question\s*:\s*", "", cleaned_chunk[:opt_matches[0].start()], flags=re.I))
                    seen_lbls = set()
                    for om in opt_matches[:4]:
                        lbl = _NUM_TO_LABEL.get(om.group(1).upper(), "A")
                        if lbl not in seen_lbls:
                            seen_lbls.add(lbl)
                            options.append({"label": lbl, "text": om.group(2).strip()})
                else:
                    bare_opts = list(re.finditer(r"(?:^|\n)\s*([A-D])\s+([^\n]+)", cleaned_chunk))
                    if len(bare_opts) >= 3:
                        stem = _clean_text(re.sub(r"^\s*Question\s*:\s*", "", cleaned_chunk[:bare_opts[0].start()], flags=re.I))
                        seen_lbls = set()
                        for om in bare_opts[:4]:
                            lbl = om.group(1).upper()
                            if lbl not in seen_lbls:
                                seen_lbls.add(lbl)
                                options.append({"label": lbl, "text": om.group(2).strip()})

            # Strip leading Section banners if present on the question block
            stem = _clean_text(re.sub(r"^(?:Section\s*:[^\n]+\n?)+", "", stem, flags=re.I))
            if not stem or len(stem) < 12 or re.match(r"^(?:Question Paper Name|Duration|Total Marks)\b", stem, re.I):
                continue

            q_type = "mcq_single" if len(options) >= 2 else "numerical"
            ans_obj: dict[str, Any] = {"is_dropped": False}
            if q_type == "numerical":
                if q_type_hint != "numerical" and not _NUMERICAL_STEM_CUE_RE.search(stem):
                    continue
                ans_obj["numerical"] = {"exact_value": None, "min_value": None, "max_value": None, "unit": None}

            prefix = "ocr" if source_hint == "nta_embedded_image" else "scan"
            issue_msg = (
                "OCR-extracted from embedded NTA image; official answer key not present in source PDF."
                if source_hint == "nta_embedded_image"
                else "OCR-extracted from scanned PDF page via PaddleOCR; no official answer key in source."
            )
            q_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sepp:{prefix}:{doc_res.sha256}:{seg_subj}:{q_num}:p{page_number}"))
            q_obj: dict[str, Any] = {
                "schema_version": "1.0.0",
                "question_id": q_id,
                "context_id": None,
                "exam_context": {
                    "exam_category": "college_entrance",
                    "exam_name": "jee-main",
                    "exam_stage": "paper-1",
                    "year": year,
                    "shift": shift_slug,
                    "paper_code": None,
                    "section_name": f"{seg_subj} {'Section B' if q_type == 'numerical' else 'Section A'}",
                    "question_number": q_num,
                    "internal_choice_group": None,
                },
                "taxonomy": {"subject": seg_subj, "chapter": None, "micro_concepts": ["unclassified"]},
                "question_type": q_type,
                "language": "en",
                "content": {"stem": stem, "has_latex": bool(_LATEX_OR_MATH_RE.search(stem))},
                "answer": ans_obj,
                "metadata": {
                    "difficulty": "medium",
                    "blooms_level": "understand",
                    "marking_scheme": {"positive_marks": 4.0, "negative_marks": 0.0 if q_type == "numerical" else 1.0},
                },
                "source_reference": {
                    "raw_file_id": raw_fid,
                    "s3_bucket": s3_bucket,
                    "s3_key": f"raw/college_entrance/jee-main/{year}/{_slugify(shift_slug)}/{Path(rel_local_path).name}",
                    "raw_sha256": doc_res.sha256,
                    "page_number": page_number,
                },
                "validation": {
                    "status": "unverified",
                    "confidence_score": 0.6 if source_hint == "nta_embedded_image" else 0.55,
                    "issues": [issue_msg],
                },
            }
            if options:
                q_obj["options"] = options
            out.append((seg_subj, q_obj))
        return out
