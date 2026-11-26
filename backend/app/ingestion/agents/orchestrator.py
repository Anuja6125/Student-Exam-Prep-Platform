"""Bounded ingestion orchestrator combining ParserDispatcher and AIIngestionAgent."""

from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.agents.ingestion_agent import AIIngestionAgent
from app.ingestion.agents.schemas import (
    AgentRecommendation,
    IngestionOrchestrationResult,
)
from app.ingestion.dispatcher import DispatchedResourceResult, ParserDispatcher

logger = get_logger(__name__)


class IngestionOrchestrator:
    """Coordinates deterministic dispatch with optional bounded Gemini reprocessing."""

    def __init__(
        self,
        dispatcher: ParserDispatcher | None = None,
        agent: AIIngestionAgent | None = None,
        max_retries: int | None = None,
    ) -> None:
        settings = get_settings()
        self.dispatcher = dispatcher or ParserDispatcher()
        self.agent = agent or AIIngestionAgent()
        self.max_retries = (
            max(0, max_retries)
            if max_retries is not None
            else max(0, settings.ingestion_max_retries)
        )

    def ingest_file_bytes(
        self,
        content: bytes,
        filename: str = "unnamed",
        language: str = "en",
    ) -> IngestionOrchestrationResult:
        """Run deterministic file dispatch, then optional bounded AI assessment/reprocessing."""
        initial = self.dispatcher.dispatch_file_bytes(
            content=content,
            filename=filename,
            language=language,
        )
        return self._run_agent_loop(
            initial=initial,
            raw_bytes=content,
            filename=filename,
            language=language,
        )

    def ingest_url(
        self,
        url: str,
        allowed_domains: list[str] | None = None,
        languages: list[str] | None = None,
        crawler: Any | None = None,
        youtube_api: Any | None = None,
    ) -> IngestionOrchestrationResult:
        """Run deterministic URL dispatch, then optional AI quality assessment."""
        initial = self.dispatcher.dispatch_url(
            url=url,
            allowed_domains=allowed_domains,
            languages=languages,
            crawler=crawler,
            youtube_api=youtube_api,
        )
        return self._run_agent_loop(
            initial=initial,
            raw_bytes=None,
            filename=url,
            language=(languages[0] if languages else "en"),
        )

    def _run_agent_loop(
        self,
        initial: DispatchedResourceResult,
        raw_bytes: bytes | None,
        filename: str,
        language: str,
    ) -> IngestionOrchestrationResult:
        current = initial
        assessments: list[AgentRecommendation] = []
        unresolved: list[str] = []
        attempts = 1

        # Do not invoke Gemini on invalid/unsupported inputs
        if current.status in {"invalid", "unsupported"}:
            return IngestionOrchestrationResult(
                initial_result=initial,
                final_result=current,
                agent_used=False,
                agent_available=self.agent.is_available(),
                attempts=attempts,
                max_retries=self.max_retries,
                status=current.status,
                unresolved_issues=list(current.errors),
            )

        if not self.agent.is_available():
            logger.info("Gemini unavailable; returning deterministic dispatcher result.")
            return IngestionOrchestrationResult(
                initial_result=initial,
                final_result=current,
                agent_used=False,
                agent_available=False,
                attempts=attempts,
                max_retries=self.max_retries,
                status="success" if current.status == "success" else (
                    "partial" if current.status == "partial" else "error"
                ),
                unresolved_issues=list(current.errors),
            )

        agent_used = False
        retries_done = 0

        while True:
            try:
                rec = self.agent.assess(current, attempt=attempts)
                agent_used = True
                assessments.append(rec)
            except Exception as exc:
                logger.warning("Gemini assessment failed; falling back to deterministic result: %s", exc)
                unresolved.append(f"AI assessment unavailable: {exc.__class__.__name__}")
                break

            unresolved.extend(rec.unresolved_issues)

            if rec.recommended_action == "accept":
                break

            if rec.recommended_action == "flag_for_human_review":
                break

            if retries_done >= self.max_retries:
                unresolved.append(
                    f"Retry limit ({self.max_retries}) reached; halting reprocessing."
                )
                break

            # Execute ONLY permitted deterministic reprocessing actions on files
            if raw_bytes is None or current.detected_file_type not in {"pdf", "png", "jpeg"}:
                unresolved.append(
                    f"Reprocessing action '{rec.recommended_action}' not applicable to {current.route_taken}."
                )
                break

            retries_done += 1
            attempts += 1

            if rec.recommended_action == "ocr_flagged_pages" and current.detected_file_type == "pdf":
                target_pages = rec.target_pages or current.pages_requiring_ocr
                current = self.dispatcher.dispatch_file_bytes(
                    content=raw_bytes,
                    filename=filename,
                    language=rec.target_language or language,
                    force_ocr_pages=target_pages,
                )
            elif rec.recommended_action == "ocr_all_pages" and current.detected_file_type == "pdf":
                current = self.dispatcher.dispatch_file_bytes(
                    content=raw_bytes,
                    filename=filename,
                    language=rec.target_language or language,
                    force_ocr_pages=[],
                )
            elif rec.recommended_action == "ocr_with_language":
                next_lang = rec.target_language or language
                current = self.dispatcher.dispatch_file_bytes(
                    content=raw_bytes,
                    filename=filename,
                    language=next_lang,
                    force_ocr_pages=(
                        rec.target_pages if (current.detected_file_type == "pdf" and rec.target_pages) else None
                    ),
                )
            else:
                unresolved.append(f"Unhandled reprocessing action: {rec.recommended_action}")
                break

        last_rec = assessments[-1] if assessments else None
        if last_rec and last_rec.recommended_action == "flag_for_human_review":
            final_status = "needs_review"
        elif unresolved and (not last_rec or not last_rec.is_complete):
            final_status = "needs_review"
        elif current.status == "success":
            final_status = "success"
        elif current.status == "partial":
            final_status = "partial"
        else:
            final_status = "error"

        return IngestionOrchestrationResult(
            initial_result=initial,
            final_result=current,
            agent_used=agent_used,
            agent_available=True,
            attempts=attempts,
            max_retries=self.max_retries,
            assessments=assessments,
            unresolved_issues=list(dict.fromkeys(unresolved)),
            status=final_status,
        )
