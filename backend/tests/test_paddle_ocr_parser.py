"""Unit tests for Phase 8 PaddleOCR integration and Docling hybrid fallback."""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.ingestion.parsers import (
    PaddleOCRParser,
    get_ocr_parser,
    parse_pdf_with_ocr_fallback,
)


def _render_text_image(
    lines: list[str],
    fmt: str = "PNG",
    size: tuple[int, int] = (900, 300),
    blur_radius: float = 0.0,
) -> bytes:
    """Create a clean or blurred synthetic image containing readable text."""
    img = Image.new("RGB", size, color="white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 36)
    except OSError:
        font = ImageFont.load_default()

    y = 40
    for line in lines:
        draw.text((40, y), line, fill="black", font=font)
        y += 60

    if blur_radius > 0:
        img = img.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _image_to_scanned_pdf(img_bytes: bytes) -> bytes:
    """Wrap a raster image into a 1-page PDF with no digital text layer."""
    with Image.open(BytesIO(img_bytes)) as img:
        rgb = img.convert("RGB")
        buf = BytesIO()
        rgb.save(buf, format="PDF", resolution=150.0)
        return buf.getvalue()


def test_clear_png_image_ocr() -> None:
    png_bytes = _render_text_image(["SEPP Exam 2024", "Question 1 Physics"], fmt="PNG")
    result = get_ocr_parser("en").ocr_image_bytes(png_bytes, filename="clear_exam.png")
    assert result.status == "success"
    assert result.parser_name == "paddleocr"
    assert result.page_count == 1
    assert "SEPP" in result.extracted_text or "Exam" in result.extracted_text
    assert len(result.pages[0].blocks) >= 1
    assert result.pages[0].blocks[0].bbox is not None
    assert result.pages[0].average_confidence is not None


def test_clear_jpg_image_ocr() -> None:
    jpg_bytes = _render_text_image(["UPSC Prelims 2024", "General Studies Paper"], fmt="JPEG")
    result = get_ocr_parser("en").ocr_image_bytes(jpg_bytes, filename="paper_scan.jpg")
    assert result.status == "success"
    assert result.page_count == 1
    assert "UPSC" in result.extracted_text or "General" in result.extracted_text


def test_scanned_pdf_triggers_paddleocr_fallback() -> None:
    """Scanned PDF is flagged by Docling and routed selectively to PaddleOCR."""
    png_bytes = _render_text_image(["Scanned NEET 2024", "Biology Section A"], fmt="PNG")
    scanned_pdf = _image_to_scanned_pdf(png_bytes)

    hybrid = parse_pdf_with_ocr_fallback(scanned_pdf, filename="scanned_neet.pdf", language="en")
    assert hybrid.docling_result.status == "needs_ocr"
    assert hybrid.docling_result.pages_requiring_ocr == [1]
    assert hybrid.ocr_pages_processed == [1]
    assert hybrid.ocr_result is not None
    assert hybrid.ocr_result.status == "success"
    assert hybrid.ocr_result.pages[0].source_type == "scanned_pdf_page"
    assert "NEET" in hybrid.ocr_result.extracted_text or "Biology" in hybrid.ocr_result.extracted_text


def test_blurry_low_quality_image_handled_safely() -> None:
    blurry_bytes = _render_text_image(["Blurry Exam Text 2024"], fmt="PNG", blur_radius=3.5)
    result = get_ocr_parser("en").ocr_image_bytes(blurry_bytes, filename="blurry.png")
    assert result.status in {"success", "empty"}
    assert result.errors == []


def test_image_with_mathematical_expression() -> None:
    math_bytes = _render_text_image(["Solve: x^2 - 5x + 6 = 0"], fmt="PNG")
    result = get_ocr_parser("en").ocr_image_bytes(math_bytes, filename="math_eq.png")
    assert result.status == "success"
    assert "5x" in result.extracted_text or "Solve" in result.extracted_text


def test_multilingual_parser_configuration() -> None:
    hi_parser = PaddleOCRParser(language="hi")
    assert hi_parser.language == "hi"
    mr_parser = PaddleOCRParser(language="mr")
    assert mr_parser.language == "mr"


def test_invalid_and_corrupted_image_handling() -> None:
    parser = get_ocr_parser("en")

    empty_res = parser.ocr_image_bytes(b"", filename="empty.png")
    assert empty_res.status == "invalid"
    assert len(empty_res.errors) > 0

    corrupt_res = parser.ocr_image_bytes(b"\x89PNG\r\n\x1a\nCORRUPT_BYTES", filename="bad.png")
    assert corrupt_res.status == "invalid"
    assert len(corrupt_res.errors) > 0
