"""Unit tests for Google Magika central file identification."""

import io
import zipfile
from pathlib import Path

from app.ingestion.identifiers import MagikaFileIdentifier, get_file_identifier

# Minimal valid file payloads for deterministic testing
SAMPLE_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
    b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
    b"%%EOF\n"
)

# Minimal valid 1x1 PNG
SAMPLE_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)

# Minimal ELF binary header (unsupported executable format)
SAMPLE_ELF = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 56


def _make_sample_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("paper.txt", "Sample examination paper content")
    return buf.getvalue()


def test_valid_pdf_identification() -> None:
    identifier = get_file_identifier()
    result = identifier.identify_bytes(SAMPLE_PDF, filename="jee_main_2024.pdf")
    assert result.status == "identified"
    assert result.is_supported is True
    assert result.detected_file_type == "pdf"
    assert result.mime_type == "application/pdf"
    assert result.confidence is not None and result.confidence > 0.5
    assert result.original_filename == "jee_main_2024.pdf"
    assert result.error is None


def test_valid_image_identification() -> None:
    identifier = get_file_identifier()
    result = identifier.identify_bytes(SAMPLE_PNG, filename="diagram.png")
    assert result.status == "identified"
    assert result.is_supported is True
    assert result.detected_file_type == "png"
    assert result.mime_type == "image/png"


def test_valid_zip_identification() -> None:
    identifier = get_file_identifier()
    result = identifier.identify_bytes(_make_sample_zip(), filename="archive.zip")
    assert result.status == "identified"
    assert result.is_supported is True
    assert result.detected_file_type == "zip"
    assert result.mime_type == "application/zip"


def test_incorrect_file_extension_is_ignored() -> None:
    """Real PDF bytes disguised with a .jpg extension must still be detected as PDF."""
    identifier = get_file_identifier()
    result = identifier.identify_bytes(SAMPLE_PDF, filename="disguised_exam.jpg")
    assert result.status == "identified"
    assert result.detected_file_type == "pdf"
    assert result.mime_type == "application/pdf"
    assert result.original_filename == "disguised_exam.jpg"


def test_unsupported_file_handling() -> None:
    identifier = get_file_identifier()
    result = identifier.identify_bytes(SAMPLE_ELF, filename="suspicious.bin")
    assert result.status == "unsupported"
    assert result.is_supported is False
    assert result.detected_file_type is not None
    assert result.error is not None


def test_invalid_empty_and_oversized_files() -> None:
    identifier = MagikaFileIdentifier(max_file_size_bytes=16)

    empty_res = identifier.identify_bytes(b"", filename="empty.pdf")
    assert empty_res.status == "invalid"
    assert empty_res.is_supported is False
    assert "empty" in (empty_res.error or "").lower()

    oversized_res = identifier.identify_bytes(SAMPLE_PDF, filename="too_large.pdf")
    assert oversized_res.status == "invalid"
    assert oversized_res.is_supported is False
    assert "exceeds maximum" in (oversized_res.error or "").lower()


def test_identify_path_sanitizes_filesystem_path(tmp_path: Path) -> None:
    identifier = get_file_identifier()

    missing = identifier.identify_path(tmp_path / "secret_dir" / "missing.pdf")
    assert missing.status == "invalid"
    assert missing.original_filename == "missing.pdf"
    assert "secret_dir" not in (missing.error or "")

    real_file = tmp_path / "nested_paper.pdf"
    real_file.write_bytes(SAMPLE_PDF)
    found = identifier.identify_path(real_file)
    assert found.status == "identified"
    assert found.detected_file_type == "pdf"
    assert found.original_filename == "nested_paper.pdf"
