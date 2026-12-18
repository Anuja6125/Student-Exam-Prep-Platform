"""Unit tests for FullPdfQuestionExtractor and AnswerKeyExtractor."""

from __future__ import annotations

from types import SimpleNamespace
import uuid

import fitz

from app.ingestion.answer_key_extractor import AnswerKeyExtractor
from app.ingestion.full_pdf_extractor import FullPdfQuestionExtractor, normalize_stem_hash


def test_full_pdf_extractor_discovers_mcq_and_numerical_and_deduplicates():
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text(
        (50, 80),
        "Q.1 What is 2+2?\n(A) 3\n(B) 4\n(C) 5\n(D) 6\n\nQ.2 Find the value of x if x^2 = 9.",
    )
    raw_id = uuid.uuid4()
    extractor = FullPdfQuestionExtractor()
    discovered = extractor.discover_questions(doc, raw_file_id=raw_id)

    assert len(discovered) == 2
    assert discovered[0].question_type == "mcq_single"
    assert len(discovered[0].options) == 4
    assert discovered[1].question_type == "numerical"
    assert discovered[1].options == []

    # Idempotency check against FakeDB containing Q.1
    class FakeDB:
        def execute(self, _stmt, _params=None):
            return SimpleNamespace(
                fetchall=lambda: [
                    SimpleNamespace(
                        question_id=uuid.uuid4(),
                        stem_markdown="What is 2+2?",
                        format_data={"source_question_key": f"{raw_id}:q1"},
                    )
                ]
            )

        def commit(self):
            pass

    stats = extractor.insert_missing_questions(
        FakeDB(), raw_file_id=raw_id, discovered=discovered, dry_run=True
    )
    assert stats == {"discovered": 2, "inserted": 1, "skipped_existing": 1}


def test_full_pdf_extractor_scanned_ocr_fallback():
    doc = fitz.open()
    doc.new_page(width=595, height=842)  # blank scanned page
    raw_id = uuid.uuid4()
    extractor = FullPdfQuestionExtractor(
        ocr_fallback_fn=lambda _pg, _pnum: "Q.1 Scanned question?\n(A) Yes\n(B) No\n(C) Maybe\n(D) None"
    )
    discovered = extractor.discover_questions(doc, raw_file_id=raw_id)
    assert len(discovered) == 1
    assert discovered[0].question_type == "mcq_single"
    assert discovered[0].stem_hash == normalize_stem_hash("Scanned question?")


def test_answer_key_extractor_parses_mcq_and_numerical():
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((50, 80), "Answer Key\n1. (B)\n2. 3\n")
    ake = AnswerKeyExtractor()
    keys = ake.extract_from_pdf(doc)
    assert keys[1] == "B"
    assert keys[2] == "3"


def test_full_pdf_extractor_nta_2021_response_sheet_format():
    doc = fitz.open()
    doc.new_page(width=595, height=842)
    nta_ocr = (
        "Based on the image provided, here is the transcription:\n\n"
        "For an electromagnetic wave travelling in free space, the relation between U_e and U_m is :\n\n"
        "**Options :**\n\n"
        "86431271. $U_e = U_m$\n\n"
        "86431272. $U_e > U_m$\n\n"
        "86431273. $U_e < U_m$\n\n"
        "86431274. $U_e = 0$\n"
    )
    raw_id = uuid.uuid4()
    extractor = FullPdfQuestionExtractor(ocr_fallback_fn=lambda _pg, _pnum: nta_ocr)
    discovered = extractor.discover_questions(doc, raw_file_id=raw_id)
    assert len(discovered) == 1
    assert discovered[0].question_type == "mcq_single"
    assert len(discovered[0].options) == 4
    assert discovered[0].options[0]["nta_option_id"] == "86431271"
    assert discovered[0].options[0]["label"] == "A"


def test_full_pdf_extractor_preserves_repeated_q_numbers_across_pages_and_is_idempotent():
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((50, 80), "Q.1 First shift question one?\n(A) 1\n(B) 2\n(C) 3\n(D) 4\n\nQ.2 First shift question two?\n(A) 5\n(B) 6\n(C) 7\n(D) 8")
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((50, 80), "Q.1 Second shift question one?\n(A) 9\n(B) 10\n(C) 11\n(D) 12")

    raw_id = uuid.uuid4()
    extractor = FullPdfQuestionExtractor(ocr_fallback_fn=lambda _pg, _pnum: "")
    discovered = extractor.discover_questions(doc, raw_file_id=raw_id)

    assert len(discovered) == 3
    keys = [q.source_question_key for q in discovered]
    assert len(set(keys)) == 3
    assert keys[0] == f"{raw_id}:p1:q1"
    assert keys[1] == f"{raw_id}:p1:q2"
    assert keys[2] == f"{raw_id}:p2:q1"

    # Reprocessing the same PDF is idempotent
    class FakeDB:
        def execute(self, _stmt, _params=None):
            return SimpleNamespace(
                fetchall=lambda: [
                    SimpleNamespace(
                        question_id=uuid.uuid4(),
                        stem_markdown=q.stem_markdown,
                        format_data={"source_question_key": q.source_question_key},
                        subject_id=uuid.uuid4(),
                    )
                    for q in discovered
                ]
            )

        def commit(self):
            pass

    stats = extractor.insert_missing_questions(FakeDB(), raw_file_id=raw_id, discovered=discovered, dry_run=True)
    assert stats == {"discovered": 3, "inserted": 0, "skipped_existing": 3}
