"""Phase 2 Taxonomy Enrichment Service with multi-signal deterministic engine, Gemini fallback, and dry-run mode."""

from __future__ import annotations

from decimal import Decimal
import json
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models import (
    Chapter,
    MicroConcept,
    PaperQuestion,
    Question,
    QuestionExplanation,
    QuestionMicroConcept,
    QuestionOption,
    Subject,
)
from app.services.jee_syllabus_catalog import (
    CANONICAL_JEE_SYLLABUS,
    DETERMINISTIC_SIGNATURES,
    SYLLABUS_SOURCE,
    SYLLABUS_VERSION,
    is_canonical_chapter,
    is_canonical_micro_concept,
)

logger = get_logger(__name__)

ClassificationMethod = Literal["deterministic", "gemini", "unclassified"]
ProposalStatus = Literal[
    "proposed",
    "applied",
    "requires_human_review",
    "skipped_verified",
    "skipped_already_classified",
]


class GeminiTaxonomyOutput(BaseModel):
    """Structured output contract for constrained Gemini fallback classification."""

    chapter_name: str | None = None
    micro_concepts: list[str] = Field(default_factory=list)
    supporting_signals: list[str] = Field(default_factory=list)
    reasoning: str = Field(..., min_length=1)


class QuestionTaxonomyProposal(BaseModel):
    """Per-question classification proposal produced in dry-run or live execution."""

    question_id: uuid.UUID
    question_number: str
    subject_name: str
    proposed_chapter: str | None = None
    proposed_micro_concepts: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    classification_method: ClassificationMethod = "unclassified"
    matched_signals: list[str] = Field(default_factory=list)
    reasoning: str
    requires_human_review: bool = False
    status: ProposalStatus


class TaxonomyEnrichmentReport(BaseModel):
    """Summary and per-question breakdown of a dry-run or applied taxonomy enrichment run."""

    dry_run: bool = True
    syllabus_source: str = SYLLABUS_SOURCE
    syllabus_version: str = SYLLABUS_VERSION
    min_confidence_threshold: float = 0.75
    total_evaluated: int = 0
    classified_count: int = 0
    requires_review_count: int = 0
    skipped_verified_count: int = 0
    skipped_already_classified_count: int = 0
    proposals: list[QuestionTaxonomyProposal] = Field(default_factory=list)


def _extract_critic_reasoning(validation_issues: list[Any] | None) -> str:
    if not validation_issues:
        return ""
    parts: list[str] = []
    for item in validation_issues:
        if isinstance(item, dict) and isinstance(item.get("critic_verification"), dict):
            summary = item["critic_verification"].get("reasoning_summary")
            if summary:
                parts.append(str(summary))
    return " ".join(parts)


class TaxonomyEnrichmentService:
    """Enriches questions with canonical JEE Main chapters and micro-concepts."""

    def __init__(
        self,
        min_confidence: float = 0.75,
        api_key: str | None = None,
        model_name: str | None = None,
        genai_client: Any | None = None,
        enable_gemini_fallback: bool | None = None,
        provider: Literal["local", "gemini", "hybrid"] | None = None,
    ) -> None:
        settings = get_settings()
        self.min_confidence = min_confidence
        self._api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model_name = model_name or settings.gemini_model
        self._client = genai_client
        if provider is not None:
            self.provider = provider
        elif genai_client is not None or api_key is not None:
            self.provider = "gemini"
        elif enable_gemini_fallback is True:
            self.provider = "hybrid"
        elif enable_gemini_fallback is False:
            self.provider = "local"
        else:
            self.provider = settings.taxonomy_provider

        if enable_gemini_fallback is None:
            self.enable_gemini_fallback = self.provider != "local"
        else:
            self.enable_gemini_fallback = enable_gemini_fallback

    def is_gemini_available(self) -> bool:
        if self.provider == "local":
            return False
        return self.enable_gemini_fallback and (
            self._client is not None or bool(self._api_key and self._api_key.strip())
        )

    def classify_question_dict(
        self,
        question: dict[str, Any],
        subject_name: str | None = None,
    ) -> QuestionTaxonomyProposal:
        """Classify an in-memory question dict using deterministic rules (and optional Gemini if configured)."""
        ec = question.get("exam_context") if isinstance(question.get("exam_context"), dict) else {}
        tax = question.get("taxonomy") if isinstance(question.get("taxonomy"), dict) else {}
        content = question.get("content") if isinstance(question.get("content"), dict) else {}
        format_data = question.get("format_data") if isinstance(question.get("format_data"), dict) else {}
        options = question.get("options") if isinstance(question.get("options"), list) else []
        exp = question.get("explanation") if isinstance(question.get("explanation"), dict) else {}

        subj = (subject_name or str(tax.get("subject") or "General")).strip()
        q_num = str(ec.get("question_number") or "?")
        try:
            q_id = uuid.UUID(str(question.get("question_id")))
        except (ValueError, TypeError):
            q_id = uuid.uuid4()

        stem_text = " ".join(
            str(x)
            for x in (
                content.get("stem") or "",
                format_data.get("assertion") or "",
                format_data.get("reason") or "",
            )
            if x
        )
        options_text = " ".join(
            f"{o.get('label', '')}: {o.get('text', '')}"
            for o in options
            if isinstance(o, dict)
        )
        reasoning_corpus = str(exp.get("solution_markdown") or "").strip()

        det_chapter, det_concepts, det_conf, det_signals, det_reason = (
            self._score_deterministic_signatures(
                subject_name=subj,
                stem_text=stem_text,
                options_text=options_text,
                reasoning_corpus=reasoning_corpus,
            )
        )
        if det_chapter and det_conf >= self.min_confidence:
            return QuestionTaxonomyProposal(
                question_id=q_id,
                question_number=q_num,
                subject_name=subj,
                proposed_chapter=det_chapter,
                proposed_micro_concepts=det_concepts,
                confidence=det_conf,
                classification_method="deterministic",
                matched_signals=det_signals,
                reasoning=det_reason,
                requires_human_review=False,
                status="proposed",
            )

        if self.is_gemini_available():
            dummy_q = Question(
                question_id=q_id,
                subject_id=uuid.uuid4(),
                question_type=str(question.get("question_type") or "mcq_single"),
                stem_markdown=stem_text or "question",
                content_hash="0" * 64,
                raw_file_id=uuid.uuid4(),
            )
            gem_prop = self._classify_with_gemini(
                q_model=dummy_q,
                subject_name=subj,
                q_num=q_num,
                stem_text=stem_text,
                options_text=options_text,
                reasoning_corpus=reasoning_corpus,
            )
            if gem_prop is not None:
                return gem_prop

        return QuestionTaxonomyProposal(
            question_id=q_id,
            question_number=q_num,
            subject_name=subj,
            proposed_chapter=None,
            proposed_micro_concepts=[],
            confidence=det_conf,
            classification_method="unclassified",
            matched_signals=det_signals,
            reasoning=(
                f"Insufficient multi-signal evidence (confidence={det_conf:.2f} < "
                f"threshold={self.min_confidence:.2f}). {det_reason}"
            ),
            requires_human_review=True,
            status="requires_human_review",
        )

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def seed_canonical_catalog(self, session: Session) -> dict[str, int]:
        """Idempotently seed canonical JEE Main subjects, chapters, and micro-concepts."""
        created = {"subjects": 0, "chapters": 0, "micro_concepts": 0}
        for subj_name, chapters_dict in CANONICAL_JEE_SYLLABUS.items():
            subj_code = subj_name.strip().lower()
            subj = session.execute(
                select(Subject).where(Subject.code == subj_code)
            ).scalar_one_or_none()
            if subj is None:
                subj = Subject(code=subj_code, name=subj_name)
                session.add(subj)
                session.flush()
                created["subjects"] += 1

            for ch_name, concepts in chapters_dict.items():
                ch = session.execute(
                    select(Chapter).where(
                        Chapter.subject_id == subj.subject_id,
                        Chapter.name == ch_name,
                    )
                ).scalar_one_or_none()
                if ch is None:
                    ch = Chapter(subject_id=subj.subject_id, name=ch_name)
                    session.add(ch)
                    session.flush()
                    created["chapters"] += 1

                for mc_name in concepts:
                    mc = session.execute(
                        select(MicroConcept).where(
                            MicroConcept.chapter_id == ch.chapter_id,
                            MicroConcept.name == mc_name,
                        )
                    ).scalar_one_or_none()
                    if mc is None:
                        mc = MicroConcept(
                            chapter_id=ch.chapter_id,
                            name=mc_name,
                            description=f"{SYLLABUS_VERSION} ({SYLLABUS_SOURCE})",
                        )
                        session.add(mc)
                        session.flush()
                        created["micro_concepts"] += 1
        return created

    def enrich_questions(
        self,
        session: Session,
        dry_run: bool = True,
        question_ids: list[uuid.UUID] | None = None,
    ) -> TaxonomyEnrichmentReport:
        """Evaluate questions and either report dry-run proposals or apply idempotent updates."""
        stmt = (
            select(Question, Subject, PaperQuestion.question_number)
            .join(Subject, Subject.subject_id == Question.subject_id)
            .outerjoin(PaperQuestion, PaperQuestion.question_id == Question.question_id)
            .order_by(PaperQuestion.display_order.asc().nulls_last(), Question.created_at.asc())
        )
        if question_ids is not None:
            stmt = stmt.where(Question.question_id.in_(question_ids))

        rows = session.execute(stmt).all()

        proposals: list[QuestionTaxonomyProposal] = []
        classified_count = 0
        review_count = 0
        skipped_verified = 0
        skipped_already = 0

        if not dry_run:
            self.seed_canonical_catalog(session)

        for q_model, subj, q_num_raw in rows:
            q_num = str(q_num_raw or q_model.question_id)

            existing_mcs = (
                session.execute(
                    select(MicroConcept.name)
                    .join(
                        QuestionMicroConcept,
                        QuestionMicroConcept.micro_concept_id == MicroConcept.micro_concept_id,
                    )
                    .where(QuestionMicroConcept.question_id == q_model.question_id)
                )
                .scalars()
                .all()
            )
            existing_ch_name: str | None = None
            if q_model.chapter_id is not None:
                ch_obj = session.get(Chapter, q_model.chapter_id)
                existing_ch_name = ch_obj.name if ch_obj else None

            # Rule 5: Never overwrite verified or human-reviewed classifications
            if (
                q_model.validation_status in {"verified", "human_reviewed"}
                and q_model.chapter_id is not None
            ):
                skipped_verified += 1
                proposals.append(
                    QuestionTaxonomyProposal(
                        question_id=q_model.question_id,
                        question_number=q_num,
                        subject_name=subj.name,
                        proposed_chapter=existing_ch_name,
                        proposed_micro_concepts=list(existing_mcs),
                        confidence=1.0,
                        classification_method="deterministic",
                        matched_signals=["preserved_verified_record"],
                        reasoning="Preserved existing verified/human-reviewed classification.",
                        requires_human_review=False,
                        status="skipped_verified",
                    )
                )
                continue

            # Rule 6: Idempotency — skip if already classified with both chapter and micro-concepts
            if q_model.chapter_id is not None and len(existing_mcs) > 0:
                skipped_already += 1
                proposals.append(
                    QuestionTaxonomyProposal(
                        question_id=q_model.question_id,
                        question_number=q_num,
                        subject_name=subj.name,
                        proposed_chapter=existing_ch_name,
                        proposed_micro_concepts=list(existing_mcs),
                        confidence=float(q_model.confidence_score or 0.9),
                        classification_method="deterministic",
                        matched_signals=["already_classified"],
                        reasoning="Question already has chapter and micro-concept mappings.",
                        requires_human_review=False,
                        status="skipped_already_classified",
                    )
                )
                continue

            # Gather full evidence bundle for this question
            opts = (
                session.execute(
                    select(QuestionOption)
                    .where(QuestionOption.question_id == q_model.question_id)
                    .order_by(QuestionOption.display_order.asc())
                )
                .scalars()
                .all()
            )
            exps = (
                session.execute(
                    select(QuestionExplanation).where(
                        QuestionExplanation.question_id == q_model.question_id
                    )
                )
                .scalars()
                .all()
            )

            proposal = self._classify_single_question(
                q_model=q_model,
                subject_name=subj.name,
                q_num=q_num,
                options=opts,
                explanations=exps,
            )

            if not dry_run and proposal.status == "proposed" and proposal.proposed_chapter:
                self._apply_proposal(session, q_model, subj, proposal)
                proposal.status = "applied"

            if proposal.status in {"proposed", "applied"}:
                classified_count += 1
            else:
                review_count += 1

            proposals.append(proposal)

        return TaxonomyEnrichmentReport(
            dry_run=dry_run,
            min_confidence_threshold=self.min_confidence,
            total_evaluated=len(rows),
            classified_count=classified_count,
            requires_review_count=review_count,
            skipped_verified_count=skipped_verified,
            skipped_already_classified_count=skipped_already,
            proposals=proposals,
        )

    def _classify_single_question(
        self,
        q_model: Question,
        subject_name: str,
        q_num: str,
        options: list[QuestionOption],
        explanations: list[QuestionExplanation],
    ) -> QuestionTaxonomyProposal:
        format_data = q_model.format_data if isinstance(q_model.format_data, dict) else {}
        stem_text = " ".join(
            str(x)
            for x in (
                q_model.stem_markdown,
                format_data.get("assertion") or "",
                format_data.get("reason") or "",
            )
            if x
        )
        options_text = " ".join(f"{o.option_label}: {o.option_text}" for o in options)
        exp_text = " ".join(e.solution_markdown for e in explanations if e.solution_markdown)
        critic_text = _extract_critic_reasoning(q_model.validation_issues)
        reasoning_corpus = f"{exp_text} {critic_text}".strip()

        # Tier 1: Multi-signal deterministic classification
        det_chapter, det_concepts, det_conf, det_signals, det_reason = (
            self._score_deterministic_signatures(
                subject_name=subject_name,
                stem_text=stem_text,
                options_text=options_text,
                reasoning_corpus=reasoning_corpus,
            )
        )

        if det_chapter and det_conf >= self.min_confidence:
            return QuestionTaxonomyProposal(
                question_id=q_model.question_id,
                question_number=q_num,
                subject_name=subject_name,
                proposed_chapter=det_chapter,
                proposed_micro_concepts=det_concepts,
                confidence=det_conf,
                classification_method="deterministic",
                matched_signals=det_signals,
                reasoning=det_reason,
                requires_human_review=False,
                status="proposed",
            )

        # Tier 2: Constrained Gemini fallback when deterministic score is below threshold
        if self.is_gemini_available():
            gem_proposal = self._classify_with_gemini(
                q_model=q_model,
                subject_name=subject_name,
                q_num=q_num,
                stem_text=stem_text,
                options_text=options_text,
                reasoning_corpus=reasoning_corpus,
            )
            if gem_proposal is not None:
                return gem_proposal

        # Rule 7: Leave uncertain classifications unclassified & flagged for human review
        return QuestionTaxonomyProposal(
            question_id=q_model.question_id,
            question_number=q_num,
            subject_name=subject_name,
            proposed_chapter=None,
            proposed_micro_concepts=[],
            confidence=det_conf,
            classification_method="unclassified",
            matched_signals=det_signals,
            reasoning=(
                f"Insufficient multi-signal evidence (confidence={det_conf:.2f} < "
                f"threshold={self.min_confidence:.2f}). {det_reason}"
            ),
            requires_human_review=True,
            status="requires_human_review",
        )

    def _score_deterministic_signatures(
        self,
        subject_name: str,
        stem_text: str,
        options_text: str,
        reasoning_corpus: str,
    ) -> tuple[str | None, list[str], float, list[str], str]:
        """Compute evidence-based confidence from multiple independent signal categories.

        Weighting model (requires >= 2 distinct signal matches; single keyword never passes):
        - First stem anchor phrase  : +0.35
        - Second stem anchor phrase : +0.20
        - Formula / LaTeX signature : +0.25 (in stem or options)
        - Option domain signal      : +0.20
        - Explanation/Critic signal : +0.15
        - Competing chapter penalty : -0.25 if another chapter scores >= 0.45
        """
        subj_code = subject_name.strip().lower()
        scored: list[tuple[float, MicroConceptSignature, list[str]]] = []

        combined_math_target = f"{stem_text} {options_text} {reasoning_corpus}"

        for sig in DETERMINISTIC_SIGNATURES:
            if sig.subject_code != subj_code:
                continue

            signals: list[str] = []
            score = 0.0

            stem_hits = [p.pattern for p in sig.stem_patterns if p.search(stem_text)]
            if len(stem_hits) >= 1:
                score += 0.35
                signals.append(f"stem_phrase:{stem_hits[0][:36]}")
            if len(stem_hits) >= 2:
                score += 0.20
                signals.append(f"stem_phrase_2:{stem_hits[1][:36]}")

            formula_hits = [
                p.pattern for p in sig.formula_patterns if p.search(combined_math_target)
            ]
            if formula_hits:
                score += 0.25
                signals.append(f"formula:{formula_hits[0][:36]}")

            opt_hits = [p.pattern for p in sig.option_patterns if p.search(options_text)]
            if opt_hits:
                score += 0.20
                signals.append(f"options:{opt_hits[0][:36]}")

            reason_hits = [
                p.pattern for p in sig.reasoning_patterns if p.search(reasoning_corpus)
            ]
            if len(reason_hits) >= 1:
                score += 0.15
                signals.append(f"reasoning:{reason_hits[0][:36]}")
            if len(reason_hits) >= 2:
                score += 0.15
                signals.append(f"reasoning_2:{reason_hits[1][:36]}")

            # Require at least 2 distinct supporting signals (never classify on a single keyword)
            if len(signals) < 2:
                score = min(score, 0.35)

            if score > 0:
                scored.append((min(1.0, round(score, 2)), sig, signals))

        if not scored:
            return None, [], 0.0, [], "No deterministic multi-signal signature matched."

        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, best_sig, best_signals = scored[0]

        # Check for competing different chapter with high score (ambiguity penalty)
        competing = [
            s for s in scored[1:] if s[1].chapter_name != best_sig.chapter_name and s[0] >= 0.45
        ]
        if competing:
            best_score = max(0.0, round(best_score - 0.25, 2))
            best_signals.append(f"ambiguity_penalty_vs:{competing[0][1].chapter_name}")

        reason = (
            f"Matched {len(best_signals)} evidence signal(s) for chapter "
            f"'{best_sig.chapter_name}' -> micro-concept '{best_sig.concept_name}'."
        )
        return (
            best_sig.chapter_name,
            [best_sig.concept_name],
            best_score,
            best_signals,
            reason,
        )

    def _classify_with_gemini(
        self,
        q_model: Question,
        subject_name: str,
        q_num: str,
        stem_text: str,
        options_text: str,
        reasoning_corpus: str,
    ) -> QuestionTaxonomyProposal | None:
        allowed_catalog = CANONICAL_JEE_SYLLABUS.get(subject_name, {})
        if not allowed_catalog:
            return None

        prompt = (
            "You are the SEPP Canonical JEE Main Taxonomy Classifier.\n"
            "Classify the question ONLY using the exact chapter names and micro-concept names "
            "from the Canonical Catalog below. Do NOT invent new chapter or micro-concept names.\n"
            "List at least 2 distinct supporting_signals from the question text/options/reasoning.\n\n"
            f"Canonical Catalog for {subject_name}:\n"
            f"{json.dumps({k: list(v) for k, v in allowed_catalog.items()}, indent=2)}\n\n"
            f"Question Stem: {stem_text}\n"
            f"Options: {options_text}\n"
            f"Solution/Critic Context: {reasoning_corpus}\n"
        )

        try:
            client = self._get_client()
            resp = client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config={
                    "response_mime_type": "application/json",
                    "response_schema": GeminiTaxonomyOutput,
                },
            )
            parsed = getattr(resp, "parsed", None)
            if isinstance(parsed, GeminiTaxonomyOutput):
                gem_out = parsed
            elif isinstance(parsed, dict):
                gem_out = GeminiTaxonomyOutput.model_validate(parsed)
            else:
                raw_text = getattr(resp, "text", None)
                if not raw_text:
                    raise ValueError("Empty Gemini response.")
                gem_out = GeminiTaxonomyOutput.model_validate_json(raw_text)
        except (ValueError, TypeError, ValidationError, Exception) as exc:
            logger.warning("Gemini taxonomy fallback failed for Q%s: %s", q_num, exc)
            return QuestionTaxonomyProposal(
                question_id=q_model.question_id,
                question_number=q_num,
                subject_name=subject_name,
                proposed_chapter=None,
                proposed_micro_concepts=[],
                confidence=0.0,
                classification_method="unclassified",
                matched_signals=["gemini_output_invalid"],
                reasoning=f"Rejected invalid Gemini output: {exc.__class__.__name__}",
                requires_human_review=True,
                status="requires_human_review",
            )

        # Strictly validate against closed-world canonical catalog
        if not is_canonical_chapter(subject_name, gem_out.chapter_name):
            return QuestionTaxonomyProposal(
                question_id=q_model.question_id,
                question_number=q_num,
                subject_name=subject_name,
                proposed_chapter=None,
                proposed_micro_concepts=[],
                confidence=0.0,
                classification_method="unclassified",
                matched_signals=["non_canonical_chapter_rejected"],
                reasoning=f"Rejected non-canonical Gemini chapter: {gem_out.chapter_name!r}",
                requires_human_review=True,
                status="requires_human_review",
            )

        valid_mcs = [
            mc
            for mc in gem_out.micro_concepts
            if is_canonical_micro_concept(subject_name, gem_out.chapter_name, mc)
        ]
        if not valid_mcs:
            return QuestionTaxonomyProposal(
                question_id=q_model.question_id,
                question_number=q_num,
                subject_name=subject_name,
                proposed_chapter=None,
                proposed_micro_concepts=[],
                confidence=0.0,
                classification_method="unclassified",
                matched_signals=["non_canonical_micro_concept_rejected"],
                reasoning=(
                    f"Rejected non-canonical Gemini micro-concepts {gem_out.micro_concepts!r} "
                    f"for chapter {gem_out.chapter_name!r}"
                ),
                requires_human_review=True,
                status="requires_human_review",
            )

        # Derive evidence-backed confidence from number of distinct supporting signals
        sig_count = len([s for s in gem_out.supporting_signals if s.strip()])
        # Base 0.60 for canonical Gemini match + 0.10 per supporting signal (capped at 0.85)
        computed_conf = round(min(0.85, 0.60 + 0.10 * sig_count), 2) if sig_count >= 2 else 0.50

        if computed_conf < self.min_confidence:
            return QuestionTaxonomyProposal(
                question_id=q_model.question_id,
                question_number=q_num,
                subject_name=subject_name,
                proposed_chapter=None,
                proposed_micro_concepts=[],
                confidence=computed_conf,
                classification_method="unclassified",
                matched_signals=gem_out.supporting_signals,
                reasoning=(
                    f"Gemini confidence ({computed_conf:.2f}) below threshold "
                    f"({self.min_confidence:.2f}): {gem_out.reasoning}"
                ),
                requires_human_review=True,
                status="requires_human_review",
            )

        return QuestionTaxonomyProposal(
            question_id=q_model.question_id,
            question_number=q_num,
            subject_name=subject_name,
            proposed_chapter=gem_out.chapter_name,
            proposed_micro_concepts=valid_mcs,
            confidence=computed_conf,
            classification_method="gemini",
            matched_signals=gem_out.supporting_signals,
            reasoning=gem_out.reasoning,
            requires_human_review=False,
            status="proposed",
        )

    def _apply_proposal(
        self,
        session: Session,
        q_model: Question,
        subj: Subject,
        proposal: QuestionTaxonomyProposal,
    ) -> None:
        """Idempotently persist a validated chapter and micro-concept mapping."""
        assert proposal.proposed_chapter is not None
        chapter = session.execute(
            select(Chapter).where(
                Chapter.subject_id == subj.subject_id,
                Chapter.name == proposal.proposed_chapter,
            )
        ).scalar_one_or_none()
        if chapter is None:
            chapter = Chapter(subject_id=subj.subject_id, name=proposal.proposed_chapter)
            session.add(chapter)
            session.flush()

        q_model.chapter_id = chapter.chapter_id
        q_model.confidence_score = Decimal(str(round(proposal.confidence, 3)))

        issues = list(q_model.validation_issues or [])
        issues = [
            item
            for item in issues
            if not (isinstance(item, dict) and "taxonomy_enrichment" in item)
        ]
        issues.append(
            {
                "taxonomy_enrichment": {
                    "syllabus_version": SYLLABUS_VERSION,
                    "chapter": proposal.proposed_chapter,
                    "micro_concepts": proposal.proposed_micro_concepts,
                    "confidence": proposal.confidence,
                    "method": proposal.classification_method,
                    "matched_signals": proposal.matched_signals,
                }
            }
        )
        q_model.validation_issues = issues

        for idx, mc_name in enumerate(proposal.proposed_micro_concepts):
            mc = session.execute(
                select(MicroConcept).where(
                    MicroConcept.chapter_id == chapter.chapter_id,
                    MicroConcept.name == mc_name,
                )
            ).scalar_one_or_none()
            if mc is None:
                mc = MicroConcept(
                    chapter_id=chapter.chapter_id,
                    name=mc_name,
                    description=f"{SYLLABUS_VERSION} ({SYLLABUS_SOURCE})",
                )
                session.add(mc)
                session.flush()

            existing_link = session.execute(
                select(QuestionMicroConcept).where(
                    QuestionMicroConcept.question_id == q_model.question_id,
                    QuestionMicroConcept.micro_concept_id == mc.micro_concept_id,
                )
            ).scalar_one_or_none()
            if existing_link is None:
                session.add(
                    QuestionMicroConcept(
                        question_id=q_model.question_id,
                        micro_concept_id=mc.micro_concept_id,
                        is_primary=(idx == 0),
                    )
                )
        session.flush()
