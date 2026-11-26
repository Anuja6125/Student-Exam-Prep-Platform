"""Deterministic Parser Dispatcher coordinating Magika, Docling, PaddleOCR, and Collectors."""

import hashlib
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.ingestion.collectors import (
    WebsiteCollector,
    YouTubeTranscriptCollector,
    ZipCollector,
    extract_youtube_video_id,
)
from app.ingestion.dispatcher.schemas import (
    DispatchedResourceResult,
    DispatchRoute,
    DispatchStatus,
)
from app.ingestion.identifiers import get_file_identifier
from app.ingestion.parsers import get_ocr_parser, parse_pdf_with_ocr_fallback

logger = get_logger(__name__)


def _sanitize_filename(filename: str | Path | None) -> str:
    if not filename:
        return "unnamed"
    name = Path(str(filename)).name.strip()
    return name if name else "unnamed"


def _sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class ParserDispatcher:
    """Central deterministic router for files and URLs using existing SEPP components."""

    def __init__(
        self,
        zip_collector: ZipCollector | None = None,
        website_collector: WebsiteCollector | None = None,
        youtube_collector: YouTubeTranscriptCollector | None = None,
    ) -> None:
        self.zip_collector = zip_collector or ZipCollector()
        self.website_collector = website_collector or WebsiteCollector()
        self.youtube_collector = youtube_collector or YouTubeTranscriptCollector()

    def dispatch_file_bytes(
        self,
        content: bytes,
        filename: str = "unnamed",
        language: str = "en",
        force_ocr_pages: list[int] | None = None,
        seen_hashes: set[str] | None = None,
    ) -> DispatchedResourceResult:
        """Identify a file with Magika and route it to the appropriate parser or collector."""
        safe_name = _sanitize_filename(filename)

        if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
            return DispatchedResourceResult(
                source_kind="file",
                original_source=safe_name,
                route_taken="invalid",
                status="invalid",
                errors=["File content is empty (0 bytes)."],
            )

        raw_bytes = bytes(content)
        digest = _sha256_hex(raw_bytes)

        if seen_hashes is not None:
            if digest in seen_hashes:
                return DispatchedResourceResult(
                    source_kind="file",
                    original_source=safe_name,
                    content_sha256=digest,
                    route_taken="unsupported",
                    status="empty",
                    warnings=[f"Skipped duplicate content (SHA-256: {digest[:12]})."],
                )
            seen_hashes.add(digest)

        id_res = get_file_identifier().identify_bytes(raw_bytes, filename=safe_name)
        if id_res.status == "invalid":
            return DispatchedResourceResult(
                source_kind="file",
                original_source=safe_name,
                content_sha256=digest,
                route_taken="invalid",
                detected_file_type=id_res.detected_file_type,
                mime_type=id_res.mime_type,
                status="invalid",
                errors=[id_res.error or "Invalid file."],
            )

        if id_res.status == "unsupported" or not id_res.is_supported:
            return DispatchedResourceResult(
                source_kind="file",
                original_source=safe_name,
                content_sha256=digest,
                route_taken="unsupported",
                detected_file_type=id_res.detected_file_type,
                mime_type=id_res.mime_type,
                status="unsupported",
                errors=[id_res.error or f"Unsupported file type: {id_res.detected_file_type}"],
            )

        ftype = id_res.detected_file_type

        if ftype == "pdf":
            return self._dispatch_pdf(
                raw_bytes=raw_bytes,
                filename=safe_name,
                digest=digest,
                mime_type=id_res.mime_type,
                language=language,
                force_ocr_pages=force_ocr_pages,
            )

        if ftype in {"png", "jpeg"}:
            return self._dispatch_image(
                raw_bytes=raw_bytes,
                filename=safe_name,
                digest=digest,
                ftype=ftype,
                mime_type=id_res.mime_type,
                language=language,
            )

        if ftype == "zip":
            return self._dispatch_zip(
                raw_bytes=raw_bytes,
                filename=safe_name,
                digest=digest,
                mime_type=id_res.mime_type,
                language=language,
                seen_hashes=seen_hashes if seen_hashes is not None else {digest},
            )

        return DispatchedResourceResult(
            source_kind="file",
            original_source=safe_name,
            content_sha256=digest,
            route_taken="unsupported",
            detected_file_type=ftype,
            mime_type=id_res.mime_type,
            status="unsupported",
            warnings=[f"No specialized parser configured for '{ftype}' yet."],
        )

    def _dispatch_pdf(
        self,
        raw_bytes: bytes,
        filename: str,
        digest: str,
        mime_type: str | None,
        language: str,
        force_ocr_pages: list[int] | None,
    ) -> DispatchedResourceResult:
        try:
            if force_ocr_pages is not None:
                ocr_res = get_ocr_parser(language=language).ocr_pdf_pages(
                    pdf_bytes=raw_bytes,
                    page_numbers=force_ocr_pages if force_ocr_pages else None,
                    filename=filename,
                )
                return DispatchedResourceResult(
                    source_kind="file",
                    original_source=filename,
                    content_sha256=digest,
                    route_taken="paddleocr_pdf",
                    detected_file_type="pdf",
                    mime_type=mime_type,
                    extracted_text=ocr_res.extracted_text,
                    page_count=ocr_res.page_count,
                    ocr_pages_processed=[p.page_number for p in ocr_res.pages],
                    payload=ocr_res.model_dump(),
                    status=ocr_res.status,
                    warnings=ocr_res.warnings,
                    errors=ocr_res.errors,
                )

            hybrid = parse_pdf_with_ocr_fallback(
                pdf_bytes=raw_bytes,
                filename=filename,
                language=language,
            )
        except Exception as exc:
            logger.exception("PDF dispatch failed for '%s'", filename)
            return DispatchedResourceResult(
                source_kind="file",
                original_source=filename,
                content_sha256=digest,
                route_taken="docling_pdf",
                detected_file_type="pdf",
                mime_type=mime_type,
                status="error",
                errors=[f"PDF processing failed: {exc.__class__.__name__}"],
            )

        doc_res = hybrid.docling_result
        ocr_res = hybrid.ocr_result

        if doc_res.status == "success":
            route: DispatchRoute = "docling_pdf"
        elif doc_res.status == "needs_ocr":
            route = "paddleocr_pdf"
        elif doc_res.status == "partial_needs_ocr":
            route = "hybrid_pdf"
        else:
            route = "docling_pdf"

        text_parts = [t for t in [doc_res.extracted_text, ocr_res.extracted_text if ocr_res else ""] if t]
        combined_text = "\n\n".join(text_parts).strip()

        warnings = list(doc_res.warnings) + (list(ocr_res.warnings) if ocr_res else [])
        errors = list(doc_res.errors) + (list(ocr_res.errors) if ocr_res else [])

        return DispatchedResourceResult(
            source_kind="file",
            original_source=filename,
            content_sha256=digest,
            route_taken=route,
            detected_file_type="pdf",
            mime_type=mime_type,
            extracted_text=combined_text,
            page_count=doc_res.page_count,
            pages_requiring_ocr=list(doc_res.pages_requiring_ocr),
            ocr_pages_processed=list(hybrid.ocr_pages_processed),
            payload=hybrid.model_dump(),
            status=hybrid.status,
            warnings=warnings,
            errors=errors,
        )

    def _dispatch_image(
        self,
        raw_bytes: bytes,
        filename: str,
        digest: str,
        ftype: str,
        mime_type: str | None,
        language: str,
    ) -> DispatchedResourceResult:
        try:
            ocr_res = get_ocr_parser(language=language).ocr_image_bytes(
                content=raw_bytes,
                filename=filename,
            )
        except Exception as exc:
            logger.exception("Image OCR dispatch failed for '%s'", filename)
            return DispatchedResourceResult(
                source_kind="file",
                original_source=filename,
                content_sha256=digest,
                route_taken="paddleocr_image",
                detected_file_type=ftype,
                mime_type=mime_type,
                status="error",
                errors=[f"Image OCR failed: {exc.__class__.__name__}"],
            )

        return DispatchedResourceResult(
            source_kind="file",
            original_source=filename,
            content_sha256=digest,
            route_taken="paddleocr_image",
            detected_file_type=ftype,
            mime_type=mime_type,
            extracted_text=ocr_res.extracted_text,
            page_count=ocr_res.page_count,
            ocr_pages_processed=[1] if ocr_res.page_count else [],
            payload=ocr_res.model_dump(),
            status=ocr_res.status,
            warnings=ocr_res.warnings,
            errors=ocr_res.errors,
        )

    def _dispatch_zip(
        self,
        raw_bytes: bytes,
        filename: str,
        digest: str,
        mime_type: str | None,
        language: str,
        seen_hashes: set[str],
    ) -> DispatchedResourceResult:
        zip_res = self.zip_collector.collect_bytes(raw_bytes, filename=filename)
        child_results: list[DispatchedResourceResult] = []
        warnings = list(zip_res.warnings)
        errors = list(zip_res.errors)

        for entry in zip_res.extracted_entries:
            if not entry.content_bytes:
                continue
            child = self.dispatch_file_bytes(
                content=entry.content_bytes,
                filename=entry.original_filename,
                language=language,
                seen_hashes=seen_hashes,
            )
            child_results.append(child)
            if child.status in {"error", "invalid"}:
                errors.append(f"Child '{entry.archive_path}' failed: {child.errors}")

        combined_text = "\n\n".join(c.extracted_text for c in child_results if c.extracted_text).strip()
        if zip_res.status in {"invalid", "empty"} and not child_results:
            status: DispatchStatus = zip_res.status
        elif (
            zip_res.status == "partial"
            or errors
            or any(c.status in {"partial", "error", "invalid"} for c in child_results)
        ):
            status = "partial" if any(c.status in {"success", "partial"} for c in child_results) else "error"
        else:
            status = "success"

        return DispatchedResourceResult(
            source_kind="file",
            original_source=filename,
            content_sha256=digest,
            route_taken="zip_collector",
            detected_file_type="zip",
            mime_type=mime_type,
            extracted_text=combined_text,
            page_count=sum(c.page_count for c in child_results),
            payload=zip_res.model_dump(),
            child_results=child_results,
            status=status,
            warnings=warnings,
            errors=errors,
        )

    def dispatch_url(
        self,
        url: str,
        allowed_domains: list[str] | None = None,
        languages: list[str] | None = None,
        crawler: Any | None = None,
        youtube_api: Any | None = None,
    ) -> DispatchedResourceResult:
        """Route a URL deterministically to YouTubeTranscriptCollector or WebsiteCollector."""
        clean_url = (url or "").strip()
        if not clean_url:
            return DispatchedResourceResult(
                source_kind="url",
                original_source="",
                route_taken="invalid",
                status="invalid",
                errors=["URL cannot be empty."],
            )

        if extract_youtube_video_id(clean_url) is not None:
            yt_collector = (
                YouTubeTranscriptCollector(api_client=youtube_api)
                if youtube_api is not None
                else self.youtube_collector
            )
            yt_res = yt_collector.collect(clean_url, languages=languages)
            return DispatchedResourceResult(
                source_kind="url",
                original_source=clean_url,
                route_taken="youtube_collector",
                extracted_text=yt_res.full_transcript,
                page_count=1 if yt_res.segments else 0,
                payload=yt_res.model_dump(),
                status=yt_res.status,
                warnings=yt_res.warnings,
                errors=yt_res.errors,
            )

        web_res = self.website_collector.collect_sync(
            clean_url,
            allowed_domains=allowed_domains,
            crawler=crawler,
        )
        combined_text = "\n\n".join(p.markdown for p in web_res.pages if p.markdown).strip()
        return DispatchedResourceResult(
            source_kind="url",
            original_source=clean_url,
            route_taken="website_collector" if web_res.status != "invalid" else "invalid",
            extracted_text=combined_text,
            page_count=web_res.page_count,
            payload=web_res.model_dump(),
            status=web_res.status,
            warnings=web_res.warnings,
            errors=web_res.errors,
        )
