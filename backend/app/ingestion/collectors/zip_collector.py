"""Secure ZIP archive collector using Python zipfile and Google Magika."""

from io import BytesIO
from pathlib import Path, PurePosixPath
import zipfile

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ingestion.collectors.schemas import (
    CollectorProvenance,
    ExtractedZipEntry,
    ZipCollectionResult,
)
from app.ingestion.identifiers import get_file_identifier

logger = get_logger(__name__)

# File types extracted for downstream Docling / PaddleOCR parser pipelines
PARSER_READY_TYPES: frozenset[str] = frozenset({"pdf", "png", "jpeg"})


def _sanitize_filename(filename: str | Path | None) -> str:
    if not filename:
        return "unnamed.zip"
    name = Path(str(filename)).name.strip()
    return name if name else "unnamed.zip"


def _is_safe_archive_path(member_name: str) -> bool:
    """Reject ZIP Slip / path traversal, absolute paths, drive letters, and null bytes."""
    if not member_name or "\x00" in member_name:
        return False
    normalized = member_name.replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("~"):
        return False
    # Reject Windows drive letters like C:/...
    if len(normalized) >= 2 and normalized[1] == ":":
        return False
    parts = PurePosixPath(normalized).parts
    if ".." in parts:
        return False
    return True


class ZipCollector:
    """Safely inspects and extracts supported PDFs/images from ZIP archives in memory."""

    def __init__(
        self,
        max_archive_size_bytes: int | None = None,
        max_extracted_size_bytes: int = 100 * 1024 * 1024,
        max_files: int = 200,
        max_nesting_depth: int = 2,
        allowed_types: frozenset[str] = PARSER_READY_TYPES,
    ) -> None:
        settings = get_settings()
        self.max_archive_size_bytes = (
            max_archive_size_bytes
            if max_archive_size_bytes is not None
            else settings.max_upload_file_size_bytes
        )
        self.max_extracted_size_bytes = max_extracted_size_bytes
        self.max_files = max_files
        self.max_nesting_depth = max_nesting_depth
        self.allowed_types = allowed_types

    def collect_bytes(
        self, content: bytes, filename: str = "unnamed.zip"
    ) -> ZipCollectionResult:
        """Validate and extract supported files from ZIP bytes without touching disk."""
        safe_name = _sanitize_filename(filename)
        provenance = CollectorProvenance(
            collector_name="zip_collector",
            collector_version="stdlib-zipfile",
            source_locator=safe_name,
        )

        if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
            return ZipCollectionResult(
                original_filename=safe_name,
                status="invalid",
                errors=["ZIP archive is empty (0 bytes)."],
                provenance=provenance,
            )

        if len(content) > self.max_archive_size_bytes:
            return ZipCollectionResult(
                original_filename=safe_name,
                status="invalid",
                errors=[
                    f"ZIP archive exceeds maximum allowed size of {self.max_archive_size_bytes} bytes."
                ],
                provenance=provenance,
            )

        extracted: list[ExtractedZipEntry] = []
        skipped: list[str] = []
        warnings: list[str] = []
        errors: list[str] = []
        seen_filenames: set[str] = set()
        duplicate_filenames: set[str] = set()
        state = {"total_entries": 0, "total_extracted_bytes": 0}

        ok = self._process_zip_bytes(
            content=bytes(content),
            prefix="",
            depth=0,
            extracted=extracted,
            skipped=skipped,
            warnings=warnings,
            errors=errors,
            seen_filenames=seen_filenames,
            duplicate_filenames=duplicate_filenames,
            state=state,
        )

        if not ok and not extracted:
            return ZipCollectionResult(
                original_filename=safe_name,
                total_entries=state["total_entries"],
                skipped_entries=skipped,
                status="invalid",
                warnings=warnings,
                errors=errors,
                provenance=provenance,
            )

        if state["total_entries"] == 0:
            warnings.append("ZIP archive contains no files.")
            status = "empty"
        elif not extracted:
            status = "empty" if not errors else "invalid"
        elif skipped or warnings or errors:
            status = "partial"
        else:
            status = "success"

        return ZipCollectionResult(
            original_filename=safe_name,
            total_entries=state["total_entries"],
            extracted_entries=extracted,
            skipped_entries=skipped,
            duplicate_filenames=sorted(duplicate_filenames),
            total_extracted_bytes=state["total_extracted_bytes"],
            status=status,
            warnings=warnings,
            errors=errors,
            provenance=provenance,
        )

    def _process_zip_bytes(
        self,
        content: bytes,
        prefix: str,
        depth: int,
        extracted: list[ExtractedZipEntry],
        skipped: list[str],
        warnings: list[str],
        errors: list[str],
        seen_filenames: set[str],
        duplicate_filenames: set[str],
        state: dict[str, int],
    ) -> bool:
        try:
            zf = zipfile.ZipFile(BytesIO(content), "r")
        except (zipfile.BadZipFile, OSError) as exc:
            errors.append(f"Corrupted or invalid ZIP archive: {exc.__class__.__name__}")
            return False

        identifier = get_file_identifier()

        with zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue

                raw_member = info.filename
                if not _is_safe_archive_path(raw_member):
                    errors.append(f"Rejected unsafe archive path (ZIP Slip): {raw_member}")
                    skipped.append(raw_member)
                    continue

                state["total_entries"] += 1
                if state["total_entries"] > self.max_files:
                    warnings.append(f"Reached maximum file limit ({self.max_files}); remaining entries skipped.")
                    skipped.append(raw_member)
                    break

                # Check declared uncompressed size before reading (zip-bomb guard)
                if state["total_extracted_bytes"] + info.file_size > self.max_extracted_size_bytes:
                    errors.append(
                        f"Extracted size limit ({self.max_extracted_size_bytes} bytes) exceeded at '{raw_member}'."
                    )
                    skipped.append(raw_member)
                    continue

                try:
                    entry_bytes = zf.read(info)
                except Exception as exc:
                    errors.append(f"Failed to read archive entry '{raw_member}': {exc.__class__.__name__}")
                    skipped.append(raw_member)
                    continue

                if state["total_extracted_bytes"] + len(entry_bytes) > self.max_extracted_size_bytes:
                    errors.append(
                        f"Actual extracted size exceeded limit ({self.max_extracted_size_bytes} bytes)."
                    )
                    skipped.append(raw_member)
                    continue

                archive_path = f"{prefix}{raw_member}" if prefix else raw_member
                base_name = _sanitize_filename(raw_member)
                id_res = identifier.identify_bytes(entry_bytes, filename=base_name)

                # Handle nested ZIP safely up to max_nesting_depth
                if id_res.detected_file_type == "zip":
                    if depth < self.max_nesting_depth:
                        self._process_zip_bytes(
                            content=entry_bytes,
                            prefix=f"{archive_path}!/",
                            depth=depth + 1,
                            extracted=extracted,
                            skipped=skipped,
                            warnings=warnings,
                            errors=errors,
                            seen_filenames=seen_filenames,
                            duplicate_filenames=duplicate_filenames,
                            state=state,
                        )
                    else:
                        warnings.append(
                            f"Skipped nested ZIP '{archive_path}' (exceeds max_nesting_depth={self.max_nesting_depth})."
                        )
                        skipped.append(archive_path)
                    continue

                if id_res.detected_file_type not in self.allowed_types:
                    warnings.append(
                        f"Skipped unsupported entry '{archive_path}' (detected: {id_res.detected_file_type or id_res.status})."
                    )
                    skipped.append(archive_path)
                    continue

                is_dup = base_name in seen_filenames
                if is_dup:
                    duplicate_filenames.add(base_name)
                seen_filenames.add(base_name)

                state["total_extracted_bytes"] += len(entry_bytes)
                extracted.append(
                    ExtractedZipEntry(
                        archive_path=archive_path,
                        original_filename=base_name,
                        detected_file_type=id_res.detected_file_type,
                        mime_type=id_res.mime_type,
                        confidence=id_res.confidence,
                        size_bytes=len(entry_bytes),
                        is_supported=True,
                        is_duplicate_filename=is_dup,
                        nesting_depth=depth,
                        content_bytes=entry_bytes,
                    )
                )

        return True
