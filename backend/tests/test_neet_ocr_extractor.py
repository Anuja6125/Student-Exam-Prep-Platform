"""Unit tests for NEET UG scanned-PDF OCR extractor."""

from __future__ import annotations

from types import SimpleNamespace

import fitz

from app.ingestion.extraction.neet_ocr_extractor import (
    NeetOcrExtractor,
    infer_neet_subject,
    is_hindi_dominant,
)


def _make_blank_pdf_bytes(num_pages: int = 2) -> bytes:
    doc = fitz.open()
    for _ in range(num_pages):
        doc.new_page(width=595, height=842)
    return doc.tobytes()


class _FakeOcrParser:
    def __init__(self, pages_blocks: dict[int, list[tuple[str, float]]]) -> None:
        self.pages_blocks = pages_blocks

    def ocr_image_bytes(self, _img_bytes: bytes, filename: str = "page_1.png"):
        page_number = int(filename.split("_")[1].split(".")[0])
        blocks = [
            SimpleNamespace(text=txt, confidence=conf)
            for txt, conf in self.pages_blocks.get(page_number, [])
        ]
        return SimpleNamespace(pages=[SimpleNamespace(blocks=blocks)])


def test_hindi_filter_and_subject_inference():
    assert is_hindi_dominant("1. एक कण का वेग") is True
    assert is_hindi_dominant("1. A particle moves with velocity v") is False
    assert infer_neet_subject(10) == "Physics"
    assert infer_neet_subject(60) == "Chemistry"
    assert infer_neet_subject(120, "BOTANY") == "Biology"


def test_neet_ocr_extractor_bilingual_dedup_and_flags():
    pdf_bytes = _make_blank_pdf_bytes(2)
    fake_ocr = _FakeOcrParser(
        {
            1: [
                ("1. Find the acceleration of the block. (1) 2 m/s^2 (2) 4 m/s^2 (3) 6 m/s^2 (4) 8 m/s^2", 0.92),
                ("1. ब्लॉक का त्वरण ज्ञात कीजिए।", 0.90),
                ("46. Which gas is most abundant? (1) N2 (2) O2", 0.60),
            ],
            2: [
                ("1. Find the acceleration of the block. (1) 2 m/s^2 (2) 4 m/s^2 (3) 6 m/s^2 (4) 8 m/s^2", 0.91),
                ("95. Powerhouse of the cell is (1) Ribosome (2) Mitochondria (3) Nucleus (4) Golgi", 0.88),
            ],
        }
    )
    extractor = NeetOcrExtractor(ocr_parser=fake_ocr, dpi=120)
    report = extractor.extract_from_pdf_bytes(pdf_bytes, raw_file_id="file-neet-2020")

    assert report.total_pages == 2
    assert report.pages_processed == 2
    assert report.ocr_failures == 0
    assert report.duplicates_skipped == 1
    assert len(report.questions) == 3
    assert report.subject_distribution == {"Physics": 1, "Chemistry": 1, "Biology": 1}
    assert report.options_complete_count == 2
    assert all(q.verification_status == "needs_review" for q in report.questions)
    assert all(q.raw_file_id == "file-neet-2020" for q in report.questions)
    chem_q = [q for q in report.questions if q.subject == "Chemistry"][0]
    assert "incomplete_options:2" in chem_q.review_reasons
    assert any(r.startswith("low_ocr_confidence:") for r in chem_q.review_reasons)
