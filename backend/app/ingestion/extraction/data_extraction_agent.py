"""Phase 13 Data Extraction Agent orchestrating Metadata, Transformation (Phase 11), and Critic (Phase 12)."""

import re
from typing import Any
import uuid

from app.core.logging import get_logger
from app.ingestion.critic import CriticSolverAgent, CriticVerificationResult
from app.ingestion.dispatcher import DispatchedResourceResult, ParserDispatcher
from app.ingestion.extraction.metadata_extractor import DeterministicMetadataExtractor
from app.ingestion.extraction.schemas import (
    DataExtractionResult,
    MetadataExtractionResult,
)
from app.ingestion.transformers import (
    QuestionTransformationAgent,
    SEPPSchemaValidator,
    TransformationMetadataInput,
    TransformationResult,
    ValidationFailureRecord,
    get_schema_validator,
)

logger = get_logger(__name__)

# Deterministic regexes for question segmentation, options, LaTeX, diagrams, and answers
_PASSAGE_BLOCK_RE = re.compile(
    r"(?:^|\n)(?:Passage|Context|Directions\s*\(Q\.\s*\d+\s*[-–to]+\s*\d+\))\s*[:\-]\s*(.+?)(?=\n(?:Q(?:uestion)?\s*\d+[\.):]|\d+[\.):])\s+|\Z)",
    re.I | re.S,
)
_QUESTION_SPLIT_RE = re.compile(
    r"(?:^|\n)(?:Q(?:uestion)?\s*(\d+)[\.):]\s*|(\d+)[\.):]\s+)",
    re.I,
)
_OPTION_RE = re.compile(
    r"(?:^|\n|\s)\(?([A-D])\)?[\.):\s]\s*([^\n(]+?)(?=(?:\s+\(?[A-D]\)?[\.):\s]|\n\(?[A-D]\)?[\.):\s]|\n(?:Answer|Ans|Explanation|Sol(?:ution)?)\s*[:\-]|\Z))",
    re.I | re.S,
)
_ANSWER_LINE_RE = re.compile(r"(?:^|\n)(?:Answer|Ans)\s*[:\-]\s*([^\n]+)", re.I)
_EXPLANATION_LINE_RE = re.compile(r"(?:^|\n)(?:Explanation|Sol(?:ution)?)\s*[:\-]\s*(.+)", re.I | re.S)
_PAGE_MARKER_RE = re.compile(r"\[PAGE\s+(\d+)\]")
_LATEX_RE = re.compile(r"(\$[^$]+\$|\\[a-zA-Z]+|\^\{?[0-9a-zA-Z]+\}?|_\{?[0-9a-zA-Z]+\}?)")
_DIAGRAM_MENTION_RE = re.compile(
    r"\b(?:figure|diagram|circuit\s+shown|graph\s+shown|image\s+below|as\s+shown\s+in\s+fig)\b",
    re.I,
)
_ASSERTION_RE = re.compile(r"Assertion\s*\(?A\)?\s*[:\-]\s*(.+?)\s*Reason\s*\(?R\)?\s*[:\-]\s*(.+)", re.I | re.S)


def _build_page_annotated_text(extraction: DispatchedResourceResult) -> str:
    """Combine digital and OCR page texts with [PAGE N] markers to handle multi-page questions."""
    payload = extraction.payload or {}
    page_map: dict[int, str] = {}

    docling = payload.get("docling_result")
    if isinstance(docling, dict):
        for p in docling.get("pages") or []:
            if isinstance(p, dict) and (p.get("text") or "").strip() and not p.get("needs_ocr"):
                page_map[int(p.get("page_number", 1))] = str(p["text"]).strip()

    ocr = payload.get("ocr_result")
    if isinstance(ocr, dict):
        for p in ocr.get("pages") or []:
            if isinstance(p, dict) and (p.get("extracted_text") or "").strip():
                page_map[int(p.get("page_number", 1))] = str(p["extracted_text"]).strip()

    if not page_map and isinstance(payload.get("pages"), list):
        for idx, p in enumerate(payload["pages"], start=1):
            if isinstance(p, dict):
                p_no = int(p.get("page_number", idx))
                txt = (p.get("text") or p.get("extracted_text") or p.get("markdown") or "").strip()
                if txt:
                    page_map[p_no] = txt

    if not page_map:
        raw_txt = (extraction.extracted_text or "").strip()
        return f"[PAGE 1]\n{raw_txt}" if raw_txt else ""

    parts = [f"[PAGE {p_no}]\n{page_map[p_no]}" for p_no in sorted(page_map)]
    return "\n\n".join(parts)


class DataExtractionAgent:
    """Coordinates ParserDispatcher -> MetadataExtractor -> QuestionTransformationAgent -> CriticSolverAgent."""

    def __init__(
        self,
        dispatcher: ParserDispatcher | None = None,
        metadata_extractor: DeterministicMetadataExtractor | None = None,
        transformer: QuestionTransformationAgent | None = None,
        critic: CriticSolverAgent | None = None,
        validator: SEPPSchemaValidator | None = None,
    ) -> None:
        self.dispatcher = dispatcher or ParserDispatcher()
        self.metadata_extractor = metadata_extractor or DeterministicMetadataExtractor()
        self.transformer = transformer or QuestionTransformationAgent()
        self.critic = critic or CriticSolverAgent()
        self.validator = validator or get_schema_validator()

    def extract_from_bytes(
        self,
        content: bytes,
        filename: str = "unnamed.pdf",
        language: str = "en",
        caller_metadata: TransformationMetadataInput | None = None,
        run_critic: bool = True,
    ) -> DataExtractionResult:
        """Run full pipeline starting from raw file bytes."""
        dispatched = self.dispatcher.dispatch_file_bytes(
            content=content,
            filename=filename,
            language=language,
        )
        return self.extract_from_dispatched(
            extraction=dispatched,
            caller_metadata=caller_metadata,
            run_critic=run_critic,
        )

    def extract_from_dispatched(
        self,
        extraction: DispatchedResourceResult,
        caller_metadata: TransformationMetadataInput | None = None,
        run_critic: bool = True,
    ) -> DataExtractionResult:
        """Run Phase 13.1 Metadata Extraction -> Phase 11/Deterministic Question Extraction -> Phase 12 Critic."""
        meta_result = self.metadata_extractor.extract(
            extraction=extraction,
            caller_metadata=caller_metadata,
        )
        t_input = meta_result.transformation_input
        annotated_text = _build_page_annotated_text(extraction)

        if not annotated_text.strip():
            empty_tr = TransformationResult(
                original_source=extraction.original_source,
                status="empty",
                warnings=["No text available for question extraction."],
            )
            return DataExtractionResult(
                original_source=extraction.original_source,
                route_taken=extraction.route_taken,
                metadata_result=meta_result,
                transformation_result=empty_tr,
                extraction_mode="empty",
                status="empty",
                warnings=list(extraction.warnings) + list(empty_tr.warnings),
                errors=list(extraction.errors),
            )

        # Prepare page-annotated DispatchedResourceResult for Phase 11 Transformer
        annotated_extraction = extraction.model_copy(update={"extracted_text": annotated_text})

        if self.transformer.is_available():
            tr_result = self.transformer.transform(
                extraction=annotated_extraction,
                metadata=t_input,
            )
            mode = "gemini_transformer"
        else:
            tr_result = self._deterministic_extract(
                annotated_text=annotated_text,
                original_source=extraction.original_source,
                meta_result=meta_result,
            )
            mode = "deterministic_fallback"

        # Enrich extracted questions with Phase 13.1 metadata, marking scheme, and answer-key matches
        self._enrich_questions_with_metadata_and_keys(
            tr_result=tr_result,
            meta_result=meta_result,
        )

        # Run Phase 12 Independent Critic/Solver Agent on every valid question
        verifications: list[CriticVerificationResult] = []
        if run_critic and tr_result.questions:
            ctx_lookup = {
                c["context_id"]: c for c in tr_result.shared_contexts if "context_id" in c
            }
            for q in tr_result.questions:
                shared_ctx = ctx_lookup.get(q.get("context_id"))
                v_res = self.critic.verify_question(q, shared_context=shared_ctx)
                verifications.append(v_res)

        all_uncertainty = list(
            dict.fromkeys(meta_result.uncertainty_flags + tr_result.uncertainty_flags)
        )
        warnings = list(
            dict.fromkeys(extraction.warnings + tr_result.warnings)
        )
        errors = list(dict.fromkeys(extraction.errors + tr_result.errors))

        if tr_result.status == "error":
            status = "error"
        elif not tr_result.questions and not tr_result.shared_contexts:
            status = "empty"
        elif tr_result.status == "partial" or tr_result.rejected_items:
            status = "partial"
        else:
            status = "success"

        return DataExtractionResult(
            original_source=extraction.original_source,
            route_taken=extraction.route_taken,
            metadata_result=meta_result,
            transformation_result=tr_result,
            questions=tr_result.questions,
            shared_contexts=tr_result.shared_contexts,
            answer_keys=tr_result.answer_keys,
            critic_verifications=verifications,
            rejected_items=tr_result.rejected_items,
            uncertainty_flags=all_uncertainty,
            extraction_mode=mode,
            status=status,
            warnings=warnings,
            errors=errors,
        )

    def _enrich_questions_with_metadata_and_keys(
        self,
        tr_result: TransformationResult,
        meta_result: MetadataExtractionResult,
    ) -> None:
        """Apply Phase 13.1 metadata/marking rules and link extracted answer-key entries."""
        t_in = meta_result.transformation_input
        key_map: dict[str, dict[str, Any]] = {}
        for ak in tr_result.answer_keys:
            for entry in ak.get("entries") or []:
                q_no = str(entry.get("question_number", "")).strip()
                if q_no:
                    key_map[q_no] = entry

        for q in tr_result.questions:
            ec = q.setdefault("exam_context", {})
            ec["exam_category"] = t_in.exam_category
            ec["exam_name"] = t_in.exam_name
            ec["year"] = t_in.year
            if meta_result.exam_stage and not ec.get("exam_stage"):
                ec["exam_stage"] = meta_result.exam_stage
            if meta_result.shift and not ec.get("shift"):
                ec["shift"] = meta_result.shift
            if meta_result.paper_code and not ec.get("paper_code"):
                ec["paper_code"] = meta_result.paper_code

            if meta_result.marking_scheme is not None:
                ms = q.setdefault("metadata", {}).setdefault("marking_scheme", {})
                if meta_result.marking_scheme.positive_marks is not None:
                    ms["positive_marks"] = meta_result.marking_scheme.positive_marks
                if meta_result.marking_scheme.negative_marks is not None:
                    ms["negative_marks"] = meta_result.marking_scheme.negative_marks

            # Map answer key entry if question lacks an answer
            q_num = str(ec.get("question_number", "")).strip()
            if q_num in key_map:
                ak_entry = key_map[q_num]
                ans = q.setdefault("answer", {"is_dropped": False})
                ans["is_dropped"] = bool(ak_entry.get("is_dropped", False))
                if ak_entry.get("correct_option_labels") and not ans.get("correct_option_labels"):
                    ans["correct_option_labels"] = ak_entry["correct_option_labels"]
                if ak_entry.get("numerical_answer") and not ans.get("numerical"):
                    ans["numerical"] = ak_entry["numerical_answer"]

    def _deterministic_extract(
        self,
        annotated_text: str,
        original_source: str,
        meta_result: MetadataExtractionResult,
    ) -> TransformationResult:
        """Deterministic regex-based question/passage extractor validated via SEPPSchemaValidator."""
        t_in = meta_result.transformation_input
        shared_contexts: list[dict[str, Any]] = []
        questions: list[dict[str, Any]] = []
        rejected: list[ValidationFailureRecord] = []
        uncertainty: list[str] = []

        active_context_id: str | None = None
        for pm in _PASSAGE_BLOCK_RE.finditer(annotated_text):
            passage_body = _PAGE_MARKER_RE.sub("", pm.group(1)).strip()
            if not passage_body:
                continue
            ctx_id = str(uuid.uuid4())
            active_context_id = ctx_id
            ctx_obj: dict[str, Any] = {
                "schema_version": "1.0.0",
                "context_id": ctx_id,
                "context_type": "reading_passage",
                "title": None,
                "language": t_in.language,
                "body_markdown": passage_body,
                "has_latex": bool(_LATEX_RE.search(passage_body)),
                "source_reference": {
                    "raw_file_id": t_in.raw_file_id,
                    "s3_bucket": t_in.s3_bucket,
                    "s3_key": t_in.s3_key,
                    "s3_version_id": t_in.s3_version_id,
                    "raw_sha256": t_in.raw_sha256,
                    "page_number": 1,
                },
            }
            errs = self.validator.validate_shared_context(ctx_obj)
            if errs:
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="shared_context",
                        item_index=len(shared_contexts),
                        errors=errs,
                        raw_item=ctx_obj,
                    )
                )
            else:
                shared_contexts.append(ctx_obj)

        matches = list(_QUESTION_SPLIT_RE.finditer(annotated_text))
        for idx, m in enumerate(matches):
            q_num = (m.group(1) or m.group(2) or str(idx + 1)).strip()
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(annotated_text)
            block = annotated_text[start:end].strip()

            # Determine page number from preceding [PAGE N] marker
            preceding = annotated_text[: m.start()]
            page_markers = _PAGE_MARKER_RE.findall(preceding)
            page_no = int(page_markers[-1]) if page_markers else 1

            # Check if question spans across a page marker inside its block
            spans_pages = bool(_PAGE_MARKER_RE.search(block))
            clean_block = _PAGE_MARKER_RE.sub(" ", block).strip()

            # Extract explanation and answer lines if present
            explanation_text: str | None = None
            exp_m = _EXPLANATION_LINE_RE.search(clean_block)
            if exp_m:
                explanation_text = exp_m.group(1).strip()
                clean_block = clean_block[: exp_m.start()].strip()

            ans_raw: str | None = None
            ans_m = _ANSWER_LINE_RE.search(clean_block)
            if ans_m:
                ans_raw = ans_m.group(1).strip()
                clean_block = clean_block[: ans_m.start()].strip()

            # Extract MCQ options if present
            opt_matches = list(_OPTION_RE.finditer(clean_block))
            options: list[dict[str, Any]] = []
            if len(opt_matches) >= 2:
                stem = clean_block[: opt_matches[0].start()].strip()
                for om in opt_matches:
                    options.append(
                        {"label": om.group(1).upper(), "text": om.group(2).strip()}
                    )
            else:
                stem = clean_block

            if not stem:
                uncertainty.append(f"Q{q_num}: Empty question stem detected.")
                continue

            has_latex = bool(_LATEX_RE.search(stem)) or any(
                bool(_LATEX_RE.search(o["text"])) for o in options
            )
            issues: list[str] = []
            if spans_pages:
                issues.append(f"Question {q_num} spans multiple pages starting at page {page_no}.")
            if _DIAGRAM_MENTION_RE.search(stem):
                issues.append("Question references a diagram/figure.")

            format_data: dict[str, Any] | None = None
            ar_m = _ASSERTION_RE.search(stem)
            if ar_m and options:
                q_type = "assertion_reason"
                format_data = {
                    "assertion": ar_m.group(1).strip(),
                    "reason": ar_m.group(2).strip(),
                }
            elif options:
                if ans_raw and "," in ans_raw:
                    q_type = "mcq_multiple"
                else:
                    q_type = "mcq_single"
            else:
                q_type = "numerical"

            answer_obj: dict[str, Any] = {"is_dropped": False}
            if q_type == "numerical":
                num_val: float | None = None
                if ans_raw:
                    try:
                        num_val = float(re.findall(r"[-+]?\d+(?:\.\d+)?", ans_raw)[0])
                    except (IndexError, ValueError):
                        num_val = None
                if num_val is None:
                    issues.append("Numerical answer not found in source text.")
                answer_obj["numerical"] = {
                    "exact_value": num_val,
                    "min_value": num_val,
                    "max_value": num_val,
                    "unit": None,
                }
            else:
                if ans_raw:
                    labels = [
                        lbl.strip().upper()
                        for lbl in re.findall(r"\b[A-D]\b", ans_raw.upper())
                    ]
                    if labels:
                        answer_obj["correct_option_labels"] = labels
                    else:
                        issues.append("Answer option label unclear in source text.")
                else:
                    issues.append("Answer not provided in source text.")

            pos_marks = (
                meta_result.marking_scheme.positive_marks
                if meta_result.marking_scheme and meta_result.marking_scheme.positive_marks is not None
                else 4.0
            )
            neg_marks = (
                meta_result.marking_scheme.negative_marks
                if meta_result.marking_scheme and meta_result.marking_scheme.negative_marks is not None
                else 1.0
            )

            q_obj: dict[str, Any] = {
                "schema_version": "1.0.0",
                "question_id": str(uuid.uuid4()),
                "context_id": active_context_id,
                "exam_context": {
                    "exam_category": t_in.exam_category,
                    "exam_name": t_in.exam_name,
                    "exam_stage": meta_result.exam_stage,
                    "year": t_in.year,
                    "shift": meta_result.shift,
                    "paper_code": meta_result.paper_code,
                    "section_name": (
                        meta_result.section_headings[0] if meta_result.section_headings else None
                    ),
                    "question_number": q_num,
                    "internal_choice_group": None,
                },
                "taxonomy": {
                    "subject": t_in.subject,
                    "chapter": None,
                    "micro_concepts": ["unclassified"],
                },
                "question_type": q_type,
                "language": t_in.language,
                "content": {"stem": stem, "has_latex": has_latex},
                "answer": answer_obj,
                "metadata": {
                    "difficulty": "medium",
                    "blooms_level": "understand",
                    "marking_scheme": {
                        "positive_marks": pos_marks,
                        "negative_marks": neg_marks,
                    },
                },
                "source_reference": {
                    "raw_file_id": t_in.raw_file_id,
                    "s3_bucket": t_in.s3_bucket,
                    "s3_key": t_in.s3_key,
                    "s3_version_id": t_in.s3_version_id,
                    "raw_sha256": t_in.raw_sha256,
                    "page_number": page_no,
                },
                "validation": {
                    "status": "unverified" if issues else "auto_validated",
                    "confidence_score": 0.75 if issues else 0.9,
                    "issues": issues,
                },
            }
            if options:
                q_obj["options"] = options
            if format_data:
                q_obj["format_data"] = format_data
            if explanation_text:
                q_obj["explanation"] = {
                    "solution_markdown": explanation_text,
                    "shortcut_method": None,
                    "provenance": "official",
                }

            errs = self.validator.validate_question(q_obj)
            if errs:
                rejected.append(
                    ValidationFailureRecord(
                        item_kind="question",
                        item_index=idx,
                        question_number=q_num,
                        errors=errs,
                        raw_item=q_obj,
                    )
                )
            else:
                questions.append(q_obj)
                for iss in issues:
                    uncertainty.append(f"Q{q_num}: {iss}")

        status = (
            "empty"
            if not questions and not rejected
            else ("error" if not questions and rejected else ("partial" if rejected else "success"))
        )
        return TransformationResult(
            original_source=original_source,
            questions=questions,
            shared_contexts=shared_contexts,
            answer_keys=[],
            rejected_items=rejected,
            uncertainty_flags=list(dict.fromkeys(uncertainty)),
            agent_used=False,
            agent_available=False,
            status=status,
        )
