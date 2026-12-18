"""Central DocumentIntelligenceAgent orchestrating specialized extraction and validation services."""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
import re
from typing import Any
import uuid

import fitz
from PIL import Image
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.ingestion.answer_key_extractor import AnswerKeyExtractor
from app.ingestion.critic.critic_agent import CriticSolverAgent
from app.ingestion.diagrams import DiagramAgentOrchestrator, PageInspector
from app.ingestion.full_pdf_extractor import FullPdfQuestionExtractor
from app.ingestion.quota_manager import (
    GeminiQuotaManager,
    GeminiResponseCache,
    QuotaBudgetExceededError,
)
from app.ingestion.schemas.document_contract import (
    DocumentExtractionPackage,
    ExtractedAnswerPayload,
    QuestionPageSpan,
    QuestionStageStatus,
    UnifiedQuestionRecord,
)
from app.models.exam_data import DocumentProcessingRun
from app.storage.s3 import S3StorageClient, get_s3_client

logger = get_logger(__name__)


class DocumentIntelligenceAgent:
    """Coordinates PageInspector, DiagramAgentOrchestrator, and CriticSolverAgent with stage checkpoints."""

    def __init__(
        self,
        *,
        s3_client: S3StorageClient | None = None,
        inspector: PageInspector | None = None,
        diagram_agent: DiagramAgentOrchestrator | None = None,
        critic_agent: CriticSolverAgent | None = None,
        quota_manager: GeminiQuotaManager | None = None,
        response_cache: GeminiResponseCache | None = None,
        full_pdf_extractor: FullPdfQuestionExtractor | None = None,
        answer_key_extractor: AnswerKeyExtractor | None = None,
    ) -> None:
        self.s3_client = s3_client or get_s3_client()
        self.inspector = inspector or PageInspector(dpi=200)
        self.diagram_agent = diagram_agent or DiagramAgentOrchestrator(inspector=self.inspector)
        self.critic_agent = critic_agent or CriticSolverAgent()
        self.quota_manager = quota_manager or GeminiQuotaManager()
        self.response_cache = response_cache or GeminiResponseCache()
        self.full_pdf_extractor = full_pdf_extractor or FullPdfQuestionExtractor()
        self.answer_key_extractor = answer_key_extractor or AnswerKeyExtractor()

    @staticmethod
    def _span_has_visual_content(
        pg: fitz.Page,
        span_bbox: list[float],
        stem_markdown: str,
    ) -> bool:
        """Return True if images/drawings intersect the question span or stem has math/visual cues."""
        pw, ph = pg.rect.width, pg.rect.height
        span_rect = fitz.Rect(
            span_bbox[0] * pw,
            span_bbox[1] * ph,
            span_bbox[2] * pw,
            span_bbox[3] * ph,
        )
        for img in pg.get_images(full=True):
            xref = img[0]
            for r in pg.get_image_rects(xref):
                if r.intersects(span_rect):
                    return True
        for d in pg.get_drawings():
            r = d.get("rect")
            if r is not None and r.width > 6.0 and r.height > 6.0:
                if r.width < pw * 0.95 and r.height < ph * 0.95 and r.intersects(span_rect):
                    return True
        return bool(
            re.search(
                r"(=|∫|∑|√|±|≤|≥|→|∞|π|θ|α|β|γ|λ|μ|ϵ|Ω|\^|_|figure|diagram|graph|circuit)",
                stem_markdown or "",
                re.IGNORECASE,
            )
        )

    def process_document(
        self,
        db: Session,
        *,
        raw_file_id: uuid.UUID,
        dry_run: bool = True,
        max_questions: int | None = None,
    ) -> DocumentExtractionPackage:
        """Process or resume a single registered PDF document with independent stage checkpoints."""
        sf = db.execute(
            text("""
                SELECT file_id, primary_source_id, s3_bucket, s3_key, sha256_checksum
                FROM archive_storage.stored_files
                WHERE file_id = :fid
            """),
            {"fid": raw_file_id},
        ).fetchone()
        if sf is None:
            raise ValueError(f"StoredFile {raw_file_id} not found")

        pdf_bytes = self.s3_client.client.get_object(Bucket=sf.s3_bucket, Key=sf.s3_key)["Body"].read()
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        total_pages = len(doc)

        # Stage 1 & 2: Full PDF question discovery + independent official answer-key extraction
        discovered_qs = self.full_pdf_extractor.discover_questions(doc, raw_file_id=raw_file_id)
        self.full_pdf_extractor.insert_missing_questions(
            db, raw_file_id=raw_file_id, discovered=discovered_qs, dry_run=dry_run
        )
        extracted_keys = self.answer_key_extractor.extract_from_pdf(doc)
        self.answer_key_extractor.apply_to_questions(
            db, raw_file_id=raw_file_id, answers=extracted_keys, dry_run=dry_run
        )

        run_row = None
        if not dry_run:
            run_row = (
                db.query(DocumentProcessingRun)
                .filter(DocumentProcessingRun.raw_file_id == raw_file_id, DocumentProcessingRun.status != "completed")
                .order_by(DocumentProcessingRun.created_at.desc())
                .first()
            )
            if run_row is None:
                run_row = DocumentProcessingRun(
                    run_id=uuid.uuid4(),
                    raw_file_id=raw_file_id,
                    status="running",
                    last_completed_page=0,
                    total_pages=total_pages,
                    stage_status={},
                )
                db.add(run_row)
                db.commit()

        q_rows = db.execute(
            text("""
                SELECT q.question_id, q.question_type, q.stem_markdown, q.format_data,
                       q.validation_status, q.source_page_number, COALESCE(s.name, 'Physics') AS subject
                FROM exam_data.questions q
                LEFT JOIN exam_data.subjects s ON s.subject_id = q.subject_id
                WHERE q.raw_file_id = :fid AND q.source_page_number IS NOT NULL
                ORDER BY q.source_page_number, q.question_id
            """),
            {"fid": raw_file_id},
        ).fetchall()
        if max_questions is not None:
            q_rows = q_rows[:max_questions]

        records: list[UnifiedQuestionRecord] = []
        errors: list[str] = []

        for r in q_rows:
            qid_str = str(r.question_id)
            fd = dict(r.format_data) if isinstance(r.format_data, dict) else {}
            prev_stages = (run_row.stage_status.get(qid_str, {}) if run_row and isinstance(run_row.stage_status, dict) else {})
            stages = QuestionStageStatus(**prev_stages) if prev_stages else QuestionStageStatus(
                text_extracted=bool((r.stem_markdown or "").strip()),
            )

            opts_rows = db.execute(
                text("SELECT option_label, option_text, is_correct FROM exam_data.question_options WHERE question_id = :qid ORDER BY option_label"),
                {"qid": r.question_id},
            ).fetchall()
            options = [{"label": o.option_label, "text": o.option_text} for o in opts_rows]
            correct_labels = [o.option_label for o in opts_rows if o.is_correct]
            extracted_ans = ExtractedAnswerPayload(correct_option_labels=correct_labels) if correct_labels else None
            if extracted_ans is not None:
                stages.answer_key_done = True

            # Compute deterministic QuestionPageSpan (excluding Correct Answer / Sol. / next Q.)
            import re as _re
            pg = doc[int(r.source_page_number) - 1]
            pw, ph = pg.rect.width, pg.rect.height
            blocks = sorted(pg.get_text("blocks"), key=lambda b: (b[1], b[0]))
            stem_words = [w for w in _re.findall(r"[a-z0-9]+", (r.stem_markdown or "")[:60].lower()) if len(w) >= 3][:4]
            stop_re = _re.compile(r"^\s*(?:Q\.?\s*\d{1,3}\s*[\.\)]|Correct\s+Answer\b|Ans\.?|Sol\.?|Solution\s*:)", _re.IGNORECASE)
            y0_pt, y1_pt, found_idx = 0.0, ph, None
            hit_stop = False
            for idx, b in enumerate(blocks):
                txt = (b[4] or "").strip()
                if not txt:
                    continue
                if found_idx is None and stem_words and sum(1 for w in stem_words if w in txt.lower()) >= min(2, len(stem_words)):
                    y0_pt = max(0.0, b[1] - 12.0)
                    found_idx = idx
                    continue
                if found_idx is not None and idx > found_idx and b[1] > y0_pt + 40.0 and stop_re.match(txt):
                    y1_pt = max(y0_pt + 40.0, b[1] - 4.0)
                    hit_stop = True
                    break
            q_spans = [
                QuestionPageSpan(
                    page_number=int(r.source_page_number),
                    bbox=[0.04, round(max(0.0, y0_pt / ph), 4), 0.96, round(min(1.0, y1_pt / ph), 4)],
                )
            ]
            if not hit_stop and int(r.source_page_number) < total_pages:
                pg2 = doc[int(r.source_page_number)]
                ph2 = pg2.rect.height
                blocks2 = sorted(pg2.get_text("blocks"), key=lambda b: (b[1], b[0]))
                y1_p2 = ph2 * 0.45
                for b2 in blocks2:
                    txt2 = (b2[4] or "").strip()
                    if b2[1] > 40.0 and stop_re.match(txt2):
                        y1_p2 = max(60.0, b2[1] - 4.0)
                        break
                q_spans.append(
                    QuestionPageSpan(
                        page_number=int(r.source_page_number) + 1,
                        bbox=[0.04, 0.03, 0.96, round(min(1.0, y1_p2 / ph2), 4)],
                    )
                )

            # Visual detection + complete-question image stage (span-scoped)
            has_math_or_visual = self._span_has_visual_content(
                pg, q_spans[0].bbox, r.stem_markdown or ""
            )
            representation = "image_based" if has_math_or_visual else "text_only"
            stages.visual_detection_done = True

            if not stages.visual_assets_done:
                if representation == "image_based":
                    diag_res = self.diagram_agent.process_page(
                        None if dry_run else db,
                        pdf_bytes=pdf_bytes,
                        raw_file_id=sf.file_id,
                        primary_source_id=sf.primary_source_id,
                        source_page_number=int(r.source_page_number),
                        questions=[{"question_id": qid_str, "stem_markdown": r.stem_markdown or ""}],
                        dry_run=dry_run,
                    )
                    if diag_res.failures:
                        errors.extend(diag_res.failures)
                    else:
                        stages.visual_assets_done = True
                else:
                    stages.visual_assets_done = True

            # Reopen skipped Critic stage if missing info was previously flagged
            prev_critic = fd.get("critic_verification") if isinstance(fd.get("critic_verification"), dict) else {}
            if stages.critic_done and prev_critic.get("skipped_reason") == "missing_info":
                stages.critic_done = False

            # Independent blind Critic stage
            if not stages.critic_done:
                q_dict = {
                    "question_id": qid_str,
                    "question_type": r.question_type,
                    "content": {"stem": r.stem_markdown or ""},
                    "options": options,
                    "answer": {"is_dropped": False, "correct_option_labels": correct_labels} if correct_labels else {},
                    "taxonomy": {"subject": r.subject},
                }
                is_fatal, fatal_reason, _ = self.critic_agent._deterministic_pre_check(q_dict)
                if is_fatal:
                    if not dry_run:
                        fd["critic_verification"] = {
                            "verification_status": "requires_human_review",
                            "skipped_reason": "missing_info",
                            "reason": fatal_reason,
                            "checked_at": datetime.now(timezone.utc).isoformat(),
                        }
                        db.execute(
                            text("UPDATE exam_data.questions SET format_data = CAST(:fd AS jsonb) WHERE question_id = :qid"),
                            {"fd": json.dumps(fd), "qid": r.question_id},
                        )
                    stages.critic_done = True
                else:
                    cache_payload = {
                        "question_id": qid_str,
                        "question_type": r.question_type,
                        "stem": r.stem_markdown or "",
                        "options": options,
                        "subject": r.subject,
                        "image_sha256": fd.get("image_sha256"),
                    }
                    cache_key = self.response_cache.build_key("critic_solver", "v1", cache_payload)
                    cached = self.response_cache.get(cache_key)
                    if cached is not None:
                        self.quota_manager.record_cache_hit()
                        c_status = cached["verification_status"]
                        ind_ans = cached.get("independent_answer")
                        conf = cached.get("confidence_score")
                    else:
                        try:
                            self.quota_manager.ensure_available(1)
                        except QuotaBudgetExceededError as exc:
                            errors.append(f"PAUSED_QUOTA_EXHAUSTED: {exc}")
                            break
                        try:
                            c_res = self.critic_agent.verify_question(q_dict)
                        except QuotaBudgetExceededError as exc:
                            errors.append(f"PAUSED_QUOTA_EXHAUSTED: {exc}")
                            break
                        c_status = c_res.verification_status
                        ind_ans = c_res.independent_answer
                        conf = c_res.confidence_score
                        if c_status in ("api_error", "rate_limit", "transient", "unavailable"):
                            errors.append(f"Critic API error for {qid_str}: {c_status}")
                            continue
                        self.response_cache.set(
                            cache_key,
                            {
                                "verification_status": c_status,
                                "independent_answer": ind_ans,
                                "confidence_score": conf,
                            },
                            dry_run=dry_run,
                        )

                    # Missing official answer key blocks final verification, not independent solving
                    final_status = c_status if correct_labels else "requires_human_review"
                    if not dry_run:
                        fd["critic_verification"] = {
                            "verification_status": final_status,
                            "independent_answer": ind_ans,
                            "extracted_answer": correct_labels if correct_labels else None,
                            "confidence_score": conf,
                            "checked_at": datetime.now(timezone.utc).isoformat(),
                        }
                        db.execute(
                            text("UPDATE exam_data.questions SET format_data = CAST(:fd AS jsonb) WHERE question_id = :qid"),
                            {"fd": json.dumps(fd), "qid": r.question_id},
                        )
                    stages.critic_done = True

            if not dry_run and run_row is not None:
                stage_map = dict(run_row.stage_status or {})
                stage_map[qid_str] = stages.model_dump()
                run_row.stage_status = stage_map
                run_row.last_completed_page = max(run_row.last_completed_page, int(r.source_page_number))
                db.commit()

            records.append(
                UnifiedQuestionRecord(
                    question_id=r.question_id,
                    representation=representation,
                    page_spans=q_spans,
                    stem_markdown=r.stem_markdown or "",
                    options=options,
                    extracted_answer=extracted_ans,
                    stage_status=stages,
                    academic_status=r.validation_status,
                )
            )

        if not dry_run and run_row is not None:
            run_row.status = "completed" if not errors else "failed"
            run_row.error_log = "\n".join(errors) if errors else None
            db.commit()

        return DocumentExtractionPackage(
            raw_file_id=sf.file_id,
            s3_key=sf.s3_key,
            sha256_checksum=sf.sha256_checksum or ("0" * 64),
            total_pages=total_pages,
            questions=records,
            errors=errors,
        )
