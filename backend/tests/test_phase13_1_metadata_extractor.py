"""Unit tests for Phase 13.1 Deterministic Metadata Extraction (no LLM calls)."""

from app.ingestion.dispatcher.schemas import DispatchedResourceResult
from app.ingestion.extraction import DeterministicMetadataExtractor
from app.ingestion.transformers.schemas import TransformationMetadataInput


def _make_resource(
    filename: str = "document.pdf",
    first_page_text: str = "",
    full_text: str | None = None,
) -> DispatchedResourceResult:
    text = full_text if full_text is not None else first_page_text
    payload = {"pages": [{"page_number": 1, "text": first_page_text}]} if first_page_text else {}
    return DispatchedResourceResult(
        source_kind="file",
        original_source=filename,
        route_taken="docling_pdf",
        detected_file_type="pdf",
        extracted_text=text,
        page_count=1,
        payload=payload,
        status="success",
    )


def test_filename_containing_exam_name_and_year() -> None:
    res = _make_resource(filename="jee-main-2024-27jan-s1-physics.pdf")
    out = DeterministicMetadataExtractor().extract(res)
    assert out.exam_name == "jee-main"
    assert out.exam_category == "college_entrance"
    assert out.year == 2024
    assert out.shift == "shift-1"
    assert out.subject == "Physics"
    assert out.field_provenance["exam_name"] == "filename"
    assert out.field_provenance["year"] == "filename"
    assert out.transformation_input.exam_name == "jee-main"
    assert out.transformation_input.year == 2024


def test_exam_metadata_found_in_first_page_text_with_sections_and_marking() -> None:
    first_page = (
        "UPSC Civil Services Preliminary Examination 2023\n"
        "General Studies Paper-1 | Set-A\n"
        "Instructions: 2 marks for each correct answer. Deducted 0.66 marks for wrong answer.\n"
        "Section A - Indian Polity\n"
        "Section B - Economy\n"
    )
    res = _make_resource(filename="scan_001.pdf", first_page_text=first_page)
    out = DeterministicMetadataExtractor().extract(res)
    assert out.exam_name == "upsc-cse"
    assert out.exam_category == "central_govt"
    assert out.exam_stage == "prelims"
    assert out.year == 2023
    assert out.paper_code == "SET-A"
    assert out.subject == "General Studies"
    assert len(out.section_headings) == 2
    assert out.marking_scheme is not None
    assert out.marking_scheme.positive_marks == 2.0
    assert out.marking_scheme.negative_marks == 0.66
    assert out.field_provenance["exam_name"] == "first_page"


def test_missing_metadata_does_not_invent_values() -> None:
    res = _make_resource(filename="random_notes.pdf", first_page_text="Some unrelated text.")
    out = DeterministicMetadataExtractor().extract(res)
    assert out.exam_name is None
    assert out.exam_category is None
    assert out.year is None
    assert out.shift is None
    assert out.paper_code is None
    assert out.subject is None
    assert out.field_provenance["exam_name"] == "unresolved"
    assert any("exam_name" in f for f in out.uncertainty_flags)


def test_conflicting_filename_and_document_metadata_flagged() -> None:
    res = _make_resource(
        filename="neet_ug_2022_paper.pdf",
        first_page_text="JEE Main 2024 Official Question Paper - Physics",
    )
    out = DeterministicMetadataExtractor().extract(res)
    # First-page text takes precedence over filename, and conflict is flagged
    assert out.exam_name == "jee-main"
    assert out.year == 2024
    conflict_fields = {c.field_name for c in out.conflicts}
    assert "exam_name" in conflict_fields
    assert "year" in conflict_fields
    assert any("Conflicting 'year'" in f for f in out.uncertainty_flags)


def test_caller_provided_metadata_takes_precedence_and_preserves_s3_provenance() -> None:
    caller = TransformationMetadataInput(
        exam_category="state_govt",
        exam_name="mpsc-rajyaseva",
        year=2021,
        subject="Indian Polity",
        raw_file_id="11111111-1111-4111-8111-111111111111",
        s3_bucket="exam-prep-datalake-c259b675",
        s3_key="raw/state-govt/mpsc/2021/paper.pdf",
        raw_sha256="a" * 64,
    )
    res = _make_resource(
        filename="upsc_2024.pdf",
        first_page_text="UPSC Prelims 2024 General Studies",
    )
    out = DeterministicMetadataExtractor().extract(res, caller_metadata=caller)
    assert out.exam_name == "mpsc-rajyaseva"
    assert out.year == 2021
    assert out.field_provenance["exam_name"] == "caller"
    assert out.transformation_input.raw_file_id == "11111111-1111-4111-8111-111111111111"
    assert out.transformation_input.s3_key == "raw/state-govt/mpsc/2021/paper.pdf"
    assert len(out.conflicts) >= 2


def test_different_shift_and_paper_code_formats() -> None:
    cbse_res = _make_resource(
        filename="cbse-class-12-physics.pdf",
        first_page_text="CBSE Class 12 Board Examination 2024 | Code 55/1/1 | Morning Shift | No negative marking",
    )
    cbse_out = DeterministicMetadataExtractor().extract(cbse_res)
    assert cbse_out.exam_name == "cbse-class-12"
    assert cbse_out.exam_category == "school_board"
    assert cbse_out.paper_code == "55/1/1"
    assert cbse_out.shift == "morning-shift"
    assert cbse_out.marking_scheme is not None
    assert cbse_out.marking_scheme.negative_marks == 0.0

    neet_res = _make_resource(
        filename="neet_2023.pdf",
        first_page_text="NEET (UG) 2023 | Code-F1 | Shift 2 | Biology",
    )
    neet_out = DeterministicMetadataExtractor().extract(neet_res)
    assert neet_out.exam_name == "neet-ug"
    assert neet_out.paper_code == "CODE-F1"
    assert neet_out.shift == "shift-2"


def test_unrecognized_document_format_handled_safely() -> None:
    empty_res = DispatchedResourceResult(
        source_kind="file",
        original_source="unknown.bin",
        route_taken="unsupported",
        extracted_text="",
        page_count=0,
        payload={},
        status="unsupported",
    )
    out = DeterministicMetadataExtractor().extract(empty_res)
    assert out.exam_name is None
    assert out.confidence_score == 0.0
    assert len(out.uncertainty_flags) >= 3
