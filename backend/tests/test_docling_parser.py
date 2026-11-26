"""Unit tests for Phase 7 Docling PDF parser integration."""

from pathlib import Path

from app.ingestion.parsers import get_pdf_parser


def _build_simple_pdf(page_contents: list[str]) -> bytes:
    """Generate a valid minimal PDF 1.4 with one or more pages of text/graphics streams."""
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages, 3: Helvetica Font
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")

    page_obj_ids: list[int] = []
    # Reserve index 1 for Pages (obj 2), index 2 for Font (obj 3)
    objects.append(b"")  # placeholder for obj 2
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for stream_body in page_contents:
        stream_bytes = stream_body.encode("latin-1")
        content_obj_id = len(objects) + 1
        objects.append(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream"
        )
        page_obj_id = len(objects) + 1
        page_obj_ids.append(page_obj_id)
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_id} 0 R >>"
            ).encode("latin-1")
        )

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>".encode("latin-1")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("latin-1"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    return bytes(out)


def _text_stream(lines: list[str], start_y: int = 720, step_y: int = 24) -> str:
    cmds = ["BT", "/F1 12 Tf"]
    y = start_y
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        cmds.append(f"1 0 0 1 72 {y} Tm ({escaped}) Tj")
        y -= step_y
    cmds.append("ET")
    return "\n".join(cmds)


def test_digital_pdf_ordinary_text() -> None:
    pdf_bytes = _build_simple_pdf(
        [
            _text_stream(
                [
                    "JEE Main 2024 Physics Examination Paper",
                    "Question 1: Calculate the equivalent resistance of the circuit.",
                    "All questions carry equal marks with negative marking.",
                ]
            )
        ]
    )
    result = get_pdf_parser().parse_bytes(pdf_bytes, filename="jee_text.pdf")
    assert result.status == "success"
    assert result.parser_name == "docling"
    assert result.page_count == 1
    assert "JEE Main 2024" in result.extracted_text
    assert result.pages_requiring_ocr == []
    assert result.errors == []


def test_pdf_with_table_content() -> None:
    # Render a grid-like table with horizontal/vertical lines and aligned cells
    table_stream = "\n".join(
        [
            "0.5 w",
            "72 700 m 450 700 l S",
            "72 675 m 450 675 l S",
            "72 650 m 450 650 l S",
            "72 625 m 450 625 l S",
            "72 700 m 72 625 l S",
            "200 700 m 200 625 l S",
            "330 700 m 330 625 l S",
            "450 700 m 450 625 l S",
            "BT /F1 11 Tf",
            "1 0 0 1 80 682 Tm (Subject) Tj",
            "1 0 0 1 210 682 Tm (Questions) Tj",
            "1 0 0 1 340 682 Tm (Marks) Tj",
            "1 0 0 1 80 657 Tm (Physics) Tj",
            "1 0 0 1 210 657 Tm (30) Tj",
            "1 0 0 1 340 657 Tm (100) Tj",
            "1 0 0 1 80 632 Tm (Chemistry) Tj",
            "1 0 0 1 210 632 Tm (30) Tj",
            "1 0 0 1 340 632 Tm (100) Tj",
            "ET",
        ]
    )
    pdf_bytes = _build_simple_pdf([table_stream])
    result = get_pdf_parser().parse_bytes(pdf_bytes, filename="exam_table.pdf")
    assert result.status == "success"
    assert result.page_count == 1
    assert "Physics" in result.extracted_text
    assert "Chemistry" in result.extracted_text


def test_pdf_with_mathematical_expressions() -> None:
    pdf_bytes = _build_simple_pdf(
        [
            _text_stream(
                [
                    "Mathematics Question: Solve the quadratic equation.",
                    "f(x) = x^2 - 5x + 6 = 0",
                    "Find the integral of sin(x) dx from 0 to pi.",
                ]
            )
        ]
    )
    result = get_pdf_parser().parse_bytes(pdf_bytes, filename="math_paper.pdf")
    assert result.status == "success"
    assert result.page_count == 1
    assert "x^2" in result.extracted_text or "5x" in result.extracted_text


def test_multipage_pdf_preserves_page_order() -> None:
    pdf_bytes = _build_simple_pdf(
        [
            _text_stream(["Page One: General Studies Paper 1 Instructions and Overview."]),
            _text_stream(["Page Two: Question 1 regarding Indian Polity and Parliament."]),
        ]
    )
    result = get_pdf_parser().parse_bytes(pdf_bytes, filename="upsc_2page.pdf")
    assert result.status == "success"
    assert result.page_count == 2
    assert [p.page_number for p in result.pages] == [1, 2]
    assert "Page One" in result.pages[0].text
    assert "Page Two" in result.pages[1].text


def test_scanned_or_blank_page_flagged_for_ocr() -> None:
    """A page with no extractable digital text must be flagged for OCR, not silently discarded."""
    pdf_bytes = _build_simple_pdf(
        [
            "q 200 0 0 200 100 400 cm 0 0 1 1 re f Q",  # Graphics-only page (simulates scanned page)
        ]
    )
    result = get_pdf_parser().parse_bytes(pdf_bytes, filename="scanned_paper.pdf")
    assert result.status == "needs_ocr"
    assert result.page_count == 1
    assert result.pages_requiring_ocr == [1]
    assert result.pages[0].needs_ocr is True
    assert result.pages[0].ocr_reason is not None


def test_corrupted_and_empty_pdf_handling(tmp_path: Path) -> None:
    parser = get_pdf_parser()

    empty_res = parser.parse_bytes(b"", filename="empty.pdf")
    assert empty_res.status == "invalid"
    assert len(empty_res.errors) > 0

    corrupt_res = parser.parse_bytes(b"%PDF-1.4\n%%CORRUPTED_GARBAGE_BYTES", filename="corrupt.pdf")
    assert corrupt_res.status == "invalid"
    assert len(corrupt_res.errors) > 0

    missing_res = parser.parse_path(tmp_path / "does_not_exist.pdf")
    assert missing_res.status == "invalid"
    assert missing_res.original_filename == "does_not_exist.pdf"
