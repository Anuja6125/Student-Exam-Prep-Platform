"""End-to-end tests for Phase 13 Data Extraction Agent (Metadata -> Extraction -> Critic)."""

from types import SimpleNamespace

from app.ingestion.critic import CriticSolverAgent, IndependentSolveOutput
from app.ingestion.dispatcher.schemas import DispatchedResourceResult
from app.ingestion.extraction import DataExtractionAgent
from app.ingestion.transformers import QuestionTransformationAgent


def _offline_agent(critic_solve: IndependentSolveOutput | None = None) -> DataExtractionAgent:
    """Create a DataExtractionAgent using deterministic extraction + mocked CriticSolverAgent."""
    offline_transformer = QuestionTransformationAgent(api_key="", genai_client=None)
    if critic_solve is not None:
        fake_gemini = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **kw: SimpleNamespace(parsed=critic_solve)
            )
        )
        critic = CriticSolverAgent(api_key="test-key", genai_client=fake_gemini)
    else:
        critic = CriticSolverAgent(api_key="", genai_client=None)
    return DataExtractionAgent(transformer=offline_transformer, critic=critic)


def test_normal_mcq_paper_with_critic_integration() -> None:
    text = (
        "UPSC Prelims 2024 | General Studies Paper-1 | Set-A\n"
        "2 marks for each correct answer. Deducted 0.66 marks for wrong answer.\n"
        "Q1. What is the SI unit of force?\n"
        "(A) Newton\n"
        "(B) Joule\n"
        "(C) Watt\n"
        "(D) Pascal\n"
        "Answer: A\n"
        "Explanation: Force is mass times acceleration (Newton).\n"
    )
    res = DispatchedResourceResult(
        source_kind="file",
        original_source="upsc_2024_gs1.pdf",
        route_taken="docling_pdf",
        detected_file_type="pdf",
        extracted_text=text,
        page_count=1,
        payload={"pages": [{"page_number": 1, "text": text}]},
        status="success",
    )
    agent = _offline_agent(
        IndependentSolveOutput(
            solvable=True,
            independent_answer="A",
            reasoning_summary="Newton is the SI unit of force.",
            confidence_score=0.98,
        )
    )
    out = agent.extract_from_dispatched(res)
    assert out.status == "success"
    assert out.metadata_result.exam_name == "upsc-cse"
    assert len(out.questions) == 1
    q = out.questions[0]
    assert q["question_type"] == "mcq_single"
    assert q["exam_context"]["question_number"] == "1"
    assert q["exam_context"]["paper_code"] == "SET-A"
    assert q["metadata"]["marking_scheme"]["positive_marks"] == 2.0
    assert q["metadata"]["marking_scheme"]["negative_marks"] == 0.66
    assert q["answer"]["correct_option_labels"] == ["A"]
    assert q["explanation"]["solution_markdown"].startswith("Force is mass")
    assert len(out.critic_verifications) == 1
    assert out.critic_verifications[0].verification_status == "verified"


def test_paper_containing_numerical_questions_and_math_latex() -> None:
    text = (
        "JEE Main 2024 | Shift 1 | Physics\n"
        "+4 marks for correct, -1 mark for wrong.\n"
        "Q24. Find equivalent resistance $R_{eq} = 4 + \\frac{6 \\times 12}{6 + 12}$ in $\\Omega$ as shown in circuit diagram.\n"
        "Answer: 8\n"
    )
    res = DispatchedResourceResult(
        source_kind="file",
        original_source="jee_main_2024.pdf",
        route_taken="docling_pdf",
        detected_file_type="pdf",
        extracted_text=text,
        page_count=1,
        payload={"pages": [{"page_number": 1, "text": text}]},
        status="success",
    )
    agent = _offline_agent(
        IndependentSolveOutput(
            solvable=True,
            independent_answer="8",
            independent_numeric_value=8.0,
            python_check_expression="4 + (6 * 12) / (6 + 12)",
            reasoning_summary="4 + 4 = 8 ohms.",
            confidence_score=0.99,
        )
    )
    out = agent.extract_from_dispatched(res)
    assert out.status == "success"
    assert len(out.questions) == 1
    q = out.questions[0]
    assert q["question_type"] == "numerical"
    assert q["content"]["has_latex"] is True
    assert q["answer"]["numerical"]["exact_value"] == 8.0
    assert any("diagram" in f.lower() for f in out.uncertainty_flags)
    assert out.critic_verifications[0].verification_status == "verified"
    assert out.critic_verifications[0].deterministic_math_check_passed is True


def test_question_with_shared_passage() -> None:
    text = (
        "CBSE Class 12 Board Examination 2024 | Physics\n"
        "Passage: Optical fibres work on Total Internal Reflection (TIR) when light travels from denser core to rarer cladding.\n"
        "Q10. Which phenomenon is used in optical fibres?\n"
        "(A) Total Internal Reflection\n"
        "(B) Diffraction\n"
        "(C) Polarization\n"
        "(D) Dispersion\n"
        "Answer: A\n"
    )
    res = DispatchedResourceResult(
        source_kind="file",
        original_source="cbse_12_2024.pdf",
        route_taken="docling_pdf",
        detected_file_type="pdf",
        extracted_text=text,
        page_count=1,
        payload={"pages": [{"page_number": 1, "text": text}]},
        status="success",
    )
    agent = _offline_agent(
        IndependentSolveOutput(
            solvable=True,
            independent_answer="A",
            reasoning_summary="Passage states optical fibres work on TIR.",
            confidence_score=0.97,
        )
    )
    out = agent.extract_from_dispatched(res)
    assert out.status == "success"
    assert len(out.shared_contexts) == 1
    assert len(out.questions) == 1
    assert out.questions[0]["context_id"] == out.shared_contexts[0]["context_id"]
    assert out.critic_verifications[0].verification_status == "verified"


def test_scanned_pdf_with_ocr_output_and_multipage_question() -> None:
    p1_ocr = (
        "NEET (UG) 2023 | Code-F1 | Biology\n"
        "Q5. Which organelle is known as the powerhouse of the cell"
    )
    p2_ocr = (
        "in eukaryotic organisms?\n"
        "(A) Mitochondria\n"
        "(B) Ribosome\n"
        "(C) Golgi apparatus\n"
        "(D) Lysosome\n"
        "Answer: A\n"
    )
    res = DispatchedResourceResult(
        source_kind="file",
        original_source="neet_2023_scanned.pdf",
        route_taken="paddleocr_pdf",
        detected_file_type="pdf",
        extracted_text=f"{p1_ocr}\n{p2_ocr}",
        page_count=2,
        ocr_pages_processed=[1, 2],
        payload={
            "ocr_result": {
                "pages": [
                    {"page_number": 1, "extracted_text": p1_ocr},
                    {"page_number": 2, "extracted_text": p2_ocr},
                ]
            }
        },
        status="success",
    )
    agent = _offline_agent(
        IndependentSolveOutput(
            solvable=True,
            independent_answer="A",
            reasoning_summary="Mitochondria produce ATP.",
            confidence_score=0.99,
        )
    )
    out = agent.extract_from_dispatched(res)
    assert out.status == "success"
    assert out.metadata_result.exam_name == "neet-ug"
    assert out.metadata_result.paper_code == "CODE-F1"
    assert len(out.questions) == 1
    q = out.questions[0]
    assert q["source_reference"]["page_number"] == 1
    assert "eukaryotic organisms" in q["content"]["stem"]
    assert any("spans multiple pages" in f for f in out.uncertainty_flags)
    assert out.critic_verifications[0].verification_status == "verified"
