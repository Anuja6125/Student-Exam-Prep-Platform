"""Tests for configurable local PDF extraction, PyMuPDF parser, taxonomy, OCR status, and deduplication."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest

from app.core.config import get_settings
from app.ingestion.critic import CriticSolverAgent
from app.ingestion.dispatcher.schemas import DispatchedResourceResult
from app.ingestion.extraction.local_jee_extractor import LocalJEEExtractor
from app.ingestion.llm import OllamaClient
from app.ingestion.parsers import PyMuPDFParser
from app.ingestion.transformers import QuestionTransformationAgent
from app.services.exam_data_service import ExtractionDatabaseMapper
from app.services.taxonomy_enrichment_service import TaxonomyEnrichmentService
from scripts.run_local_extraction_pipeline import _deduplicate_bundle, audit_manifest


def _build_synthetic_multi_page_pdf(pdf_path: Path) -> None:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text(
        (50, 50),
        "Physics\n"
        "This header note explains general instructions for the test.\n"
        "Q. 1 A ball moves in a circular path of radius r with centripetal acceleration.\n"
        "What is angular velocity w?\n"
        "Option 1:\n"
        "10 rad/s\n"
        "Option 2:\n"
        "40 rad/s\n",
    )
    p2 = doc.new_page()
    p2.insert_text(
        (50, 50),
        "Option 3:\n"
        "20 rad/s\n"
        "Option 4:\n"
        "5 rad/s\n"
        "Correct Answer:\n"
        "40 rad/s\n"
        "Solution:\n"
        "Using circular motion centripetal force F = mv^2 / r = mw^2 r, The correct option is (2).\n"
        "\n"
        "Q. 2 Find the speed in m/s when acceleration becomes zero. Calculate the value.\n"
        "Correct Answer:\n"
        "52\n"
        "Solution:\n"
        "Hence, the answer is (52).\n"
        "\n"
        "Chemistry\n"
        "Q. 1 Identify the unknown reagent behavior in laboratory glassware under dark conditions.\n"
        "Option 1:\nRed precipitate\n"
        "Option 2:\nBlue crystal\n"
        "Option 3:\nWhite smoke\n"
        "Option 4:\nClear liquid\n"
        "Correct Answer:\nBlue crystal\n",
    )
    doc.save(str(pdf_path))
    doc.close()


def test_configurable_providers_disable_gemini_by_default_and_allow_switching(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    assert settings.extraction_provider == "local"
    assert settings.critic_provider == "local"
    assert settings.taxonomy_provider == "local"
    assert settings.ollama_enabled is False

    # Even with a non-empty gemini_api_key in Settings, provider='local' must never invoke Gemini
    monkeypatch.setattr(settings, "gemini_api_key", "dummy-key")
    tx_local = QuestionTransformationAgent()
    critic_local = CriticSolverAgent()
    tax_local = TaxonomyEnrichmentService()
    assert tx_local.is_available() is False
    assert critic_local.is_available() is False
    assert tax_local.is_gemini_available() is False

    # Switching provider to 'gemini' / 'hybrid' restores availability immediately
    tx_gem = QuestionTransformationAgent(provider="gemini")
    critic_gem = CriticSolverAgent(provider="gemini")
    tax_hybrid = TaxonomyEnrichmentService(provider="hybrid")
    assert tx_gem.is_available() is True
    assert critic_gem.is_available() is True
    assert tax_hybrid.is_gemini_available() is True

    # Optional Ollama stays unavailable without downloads or daemon errors
    ollama = OllamaClient(enabled=False)
    assert ollama.is_available() is False
    assert ollama.generate_json("{}") is None


def test_manifest_audit_counts_all_118_verified_pdfs() -> None:
    manifest = Path(__file__).resolve().parents[1] / "sample_data" / "jee_main_papers" / "source_manifest.json"
    if not manifest.exists():
        pytest.skip("source_manifest.json not present")
    audit = audit_manifest(manifest)
    assert audit["total_verified_pdfs"] == 118
    assert audit["native_digital_text_count"] == 35
    assert audit["embedded_image_pdfs_count"] == 82
    assert audit["scanned_pdfs_count"] == 1


def test_local_pymupdf_extraction_boundaries_answers_taxonomy_and_dedup(tmp_path: Path) -> None:
    pdf_path = tmp_path / "jee_main_2024_sample.pdf"
    _build_synthetic_multi_page_pdf(pdf_path)

    parsed = PyMuPDFParser().parse_path(pdf_path)
    assert parsed.page_count == 2
    assert all(p.category == "native_text" for p in parsed.pages)

    extractor = LocalJEEExtractor()
    bundles = extractor.extract_pdf(
        pdf_path,
        manifest_entry={
            "year": 2024,
            "exam_date": "2024-04-04",
            "shift": "shift-1",
            "subject_scope": ["Physics", "Chemistry"],
            "content_format": "native_digital_text_questions",
            "local_path": pdf_path.name,
        },
        use_ocr=False,
    )
    assert len(bundles) == 2
    by_subj = {b.metadata_result.subject: b for b in bundles}

    phy = by_subj["Physics"]
    assert len(phy.questions) == 2
    # Multi-page Q.1 MCQ matched option B cleanly from Correct Answer & Solution
    q1 = phy.questions[0]
    assert q1["exam_context"]["question_number"] == "1"
    assert q1["question_type"] == "mcq_single"
    assert len(q1["options"]) == 4
    assert q1["answer"]["correct_option_labels"] == ["B"]
    assert q1["taxonomy"]["chapter"] == "Laws of Motion"
    assert q1["validation"]["status"] == "auto_validated"

    # Numerical Q.2 extracted exact value 52 without treating prose paragraph as a question
    q2 = phy.questions[1]
    assert q2["question_type"] == "numerical"
    assert q2["answer"]["numerical"]["exact_value"] == 52.0
    assert len(phy.answer_keys) == 1
    assert len(phy.answer_keys[0]["entries"]) == 2

    # Unclassified Chemistry question retains explicit pending_classification marker
    chem = by_subj["Chemistry"]
    assert len(chem.questions) == 1
    cq1 = chem.questions[0]
    assert cq1["taxonomy"]["chapter"] is None
    assert cq1["taxonomy"]["micro_concepts"] == ["unclassified"]
    assert any(
        isinstance(iss, str) and iss.startswith("pending_classification:")
        for iss in cq1["validation"]["issues"]
    )

    # DB mapper compatibility + deduplication verification
    mapped = ExtractionDatabaseMapper().map_result(phy)
    assert len(mapped.questions) == 2
    seen_hashes: set[str] = set()
    seen_stems: set[str] = set()
    b1, dup1 = _deduplicate_bundle(phy, seen_hashes, seen_stems)
    b2, dup2 = _deduplicate_bundle(phy, seen_hashes, seen_stems)
    assert len(b1.questions) == 2 and dup1 == 0
    assert len(b2.questions) == 0 and dup2 == 2


def test_ocr_extracted_questions_remain_unverified_and_without_guessed_answers(tmp_path: Path) -> None:
    # Create an image-only PDF page with clean printed MCQ text (never marked verified even if OCR succeeds)
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1100, 650), color="white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 28)
    except OSError:
        font = ImageFont.load_default()
    lines = [
        "Physics",
        "Q. 1 A body of mass 2 kg accelerates at 3 m/s^2. Find force in N:",
        "(1) 2 N",
        "(2) 4 N",
        "(3) 6 N",
        "(4) 8 N",
    ]
    y = 40
    for ln in lines:
        draw.text((40, y), ln, fill="black", font=font)
        y += 65

    scan_pdf = tmp_path / "scanned_phy_2021.pdf"
    img.save(str(scan_pdf), format="PDF", resolution=150.0)

    class _MockOCR:
        def ocr_image_bytes(self, content: bytes, filename: str = "p.png", page_number: int = 1):
            return SimpleNamespace(extracted_text="\n".join(lines), status="success")

    extractor = LocalJEEExtractor(ocr_parser=_MockOCR())
    bundles = extractor.extract_pdf(
        scan_pdf,
        manifest_entry={
            "year": 2021,
            "exam_date": "2021-03-16",
            "shift": "shift-1",
            "subject_scope": ["Physics"],
            "content_format": "scanned_image_pdf_requires_ocr",
            "local_path": scan_pdf.name,
        },
        use_ocr=True,
    )
    assert len(bundles) == 1
    q = bundles[0].questions[0]
    assert q["validation"]["status"] == "unverified"
    assert "correct_option_labels" not in q["answer"]


def test_tcs_ion_and_nta_itemcode_ocr_formats_parse_cleanly(tmp_path: Path) -> None:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (900, 500), color="white")
    ImageDraw.Draw(img).rectangle([10, 10, 100, 60], outline="black")
    scan_pdf = tmp_path / "tcs_ion_scan.pdf"
    img.save(str(scan_pdf), format="PDF", resolution=120.0)

    tcs_ocr_text = (
        "For an electromagnetic wave travelling in free space, the relation between average energy densities is:\n"
        "Options :\n"
        "Ue = Um\n"
        "864351271.\n"
        "Ue != Um\n"
        "864351272.\n"
        "Ue = 2Um\n"
        "864351273.\n"
        "Ue = 4Um\n"
        "864351274.\n"
        "Question Number : 2 Question Id : 86435192 Question Type : MCQ Option Shuffling : Yes\n"
        "Correct Marks : 4 Wrong Marks : 1\n"
        "Topic Name:Mathematics-Section A\n"
        "Find the determinant of an orthogonal matrix of order 3.\n"
        "Options :\n"
        "1. 1 or -1\n"
        "2. 0\n"
        "3. 3\n"
        "4. -3\n"
    )

    class _MockTcsOCR:
        def ocr_image_bytes(self, content: bytes, filename: str = "p.png", page_number: int = 1):
            return SimpleNamespace(extracted_text=tcs_ocr_text, status="success")

    bundles = LocalJEEExtractor(ocr_parser=_MockTcsOCR()).extract_pdf(
        scan_pdf,
        manifest_entry={
            "year": 2021,
            "exam_date": "2021-03-16",
            "shift": "shift-1",
            "subject_scope": ["Physics", "Mathematics"],
            "content_format": "scanned_image_pdf_requires_ocr",
            "local_path": scan_pdf.name,
        },
        use_ocr=True,
    )
    by_subj = {b.metadata_result.subject: b for b in bundles}
    assert "Physics" in by_subj
    assert "Mathematics" in by_subj
    q1 = by_subj["Physics"].questions[0]
    assert q1["exam_context"]["question_number"] == "1"
    assert [o["text"] for o in q1["options"]] == ["Ue = Um", "Ue != Um", "Ue = 2Um", "Ue = 4Um"]
    assert q1["validation"]["status"] == "unverified"
    assert "correct_option_labels" not in q1["answer"]

    q2 = by_subj["Mathematics"].questions[0]
    assert q2["exam_context"]["question_number"] == "2"
    assert [o["label"] for o in q2["options"]] == ["A", "B", "C", "D"]
    assert q2["options"][0]["text"] == "1 or -1"
    assert q2["validation"]["status"] == "unverified"
