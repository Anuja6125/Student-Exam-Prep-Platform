"""Phase 10 integration & unit tests for ParserDispatcher, AIIngestionAgent, and Orchestrator."""

from io import BytesIO
from types import SimpleNamespace
import zipfile

from PIL import Image, ImageDraw, ImageFont

from app.ingestion.agents import (
    AIIngestionAgent,
    AgentRecommendation,
    IngestionOrchestrator,
)
from app.ingestion.dispatcher import DispatchedResourceResult, ParserDispatcher

SAMPLE_ELF = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 56


def _build_simple_pdf(page_contents: list[str]) -> bytes:
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    page_ids: list[int] = []
    for body in page_contents:
        sb = body.encode("latin-1")
        cid = len(objects) + 1
        objects.append(f"<< /Length {len(sb)} >>\nstream\n".encode("latin-1") + sb + b"\nendstream")
        pid = len(objects) + 1
        page_ids.append(pid)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>".encode("latin-1")
        )
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {len(page_ids)} >>".encode("latin-1")
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("latin-1") + obj + b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("latin-1"))
    return bytes(out)


def _text_stream(text: str) -> str:
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 12 Tf 1 0 0 1 72 720 Tm ({esc}) Tj ET"


def _render_png(text: str) -> bytes:
    img = Image.new("RGB", (800, 200), color="white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    draw.text((30, 60), text, fill="black", font=font)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _build_zip(entries: dict[str, bytes]) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for k, v in entries.items():
            zf.writestr(k, v)
    return buf.getvalue()


class _FakeGeminiClient:
    """Mock Google GenAI client returning scripted responses without paid API calls."""

    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.models = self

    def generate_content(self, **kwargs: object) -> object:
        self.calls += 1
        item = self._responses[min(self.calls - 1, len(self._responses) - 1)]
        if isinstance(item, Exception):
            raise item
        return item


# ---------------------------------------------------------------------------
# 1. Deterministic Parser Dispatcher Routing Tests
# ---------------------------------------------------------------------------


def test_digital_pdf_routing() -> None:
    pdf = _build_simple_pdf([_text_stream("JEE Main 2024 Physics Digital Paper Question 1.")])
    res = ParserDispatcher().dispatch_file_bytes(pdf, filename="digital.pdf")
    assert res.route_taken == "docling_pdf"
    assert res.status == "success"
    assert res.ocr_pages_processed == []
    assert "JEE Main 2024" in res.extracted_text


def test_scanned_pdf_routing() -> None:
    png = _render_png("Scanned Exam Page 2024")
    with Image.open(BytesIO(png)) as img:
        buf = BytesIO()
        img.convert("RGB").save(buf, format="PDF", resolution=150.0)
        scanned_pdf = buf.getvalue()

    res = ParserDispatcher().dispatch_file_bytes(scanned_pdf, filename="scanned.pdf")
    assert res.route_taken == "paddleocr_pdf"
    assert res.ocr_pages_processed == [1]
    assert res.status == "success"


def test_mixed_pdf_routing() -> None:
    # Page 1 has digital text; Page 2 is graphics-only (needs OCR)
    mixed_pdf = _build_simple_pdf(
        [
            _text_stream("Page 1 Digital Instructions for UPSC Prelims Examination."),
            "q 100 0 0 100 50 500 cm 0 0 1 1 re f Q",
        ]
    )
    res = ParserDispatcher().dispatch_file_bytes(mixed_pdf, filename="mixed.pdf")
    assert res.route_taken == "hybrid_pdf"
    assert res.pages_requiring_ocr == [2]
    assert res.ocr_pages_processed == [2]
    assert "UPSC Prelims" in res.extracted_text


def test_image_routing() -> None:
    png = _render_png("CBSE Class 10 Science")
    res = ParserDispatcher().dispatch_file_bytes(png, filename="diagram.png")
    assert res.route_taken == "paddleocr_image"
    assert res.status == "success"
    assert "CBSE" in res.extracted_text or "Science" in res.extracted_text


def test_zip_collector_integration_and_partial_failure() -> None:
    digital_pdf = _build_simple_pdf([_text_stream("ZIP Contained Digital Paper Content.")])
    zbytes = _build_zip(
        {
            "papers/valid.pdf": digital_pdf,
            "papers/malware.bin": SAMPLE_ELF,  # unsupported -> skipped, partial result preserved
        }
    )
    res = ParserDispatcher().dispatch_file_bytes(zbytes, filename="bundle.zip")
    assert res.route_taken == "zip_collector"
    assert res.status == "partial"
    assert len(res.child_results) == 1
    assert "ZIP Contained Digital" in res.extracted_text


def test_website_collector_integration() -> None:
    class _FakeCrawler:
        async def arun(self, url: str) -> object:
            return SimpleNamespace(
                success=True,
                markdown="# NTA Official Notice\n\nExam dates announced.",
                metadata={"title": "NTA Notice"},
                links={"internal": [], "external": []},
            )

    res = ParserDispatcher().dispatch_url("https://nta.ac.in/notice", crawler=_FakeCrawler())
    assert res.route_taken == "website_collector"
    assert res.status == "success"
    assert "Exam dates announced" in res.extracted_text


def test_youtube_collector_integration() -> None:
    class _FakeTranscript:
        language = "English"
        language_code = "en"
        is_generated = False

        def fetch(self) -> list[dict]:
            return [{"text": "Polity revision lecture.", "start": 0.0, "duration": 2.0}]

    class _FakeYT:
        def list(self, vid: str) -> object:
            return SimpleNamespace(find_transcript=lambda langs: _FakeTranscript())

    res = ParserDispatcher().dispatch_url(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ", youtube_api=_FakeYT()
    )
    assert res.route_taken == "youtube_collector"
    assert res.status == "success"
    assert "Polity revision" in res.extracted_text


def test_unsupported_file_and_invalid_url() -> None:
    disp = ParserDispatcher()

    unsup = disp.dispatch_file_bytes(SAMPLE_ELF, filename="bad.bin")
    assert unsup.status == "unsupported"
    assert unsup.route_taken == "unsupported"

    inv_url = disp.dispatch_url("not-a-url")
    assert inv_url.status == "invalid"
    assert inv_url.route_taken == "invalid"


def test_parser_failure_handled_gracefully(monkeypatch) -> None:
    def _boom(**kwargs):
        raise RuntimeError("Simulated parser crash")

    monkeypatch.setattr(
        "app.ingestion.dispatcher.parser_dispatcher.parse_pdf_with_ocr_fallback", _boom
    )
    pdf = _build_simple_pdf([_text_stream("Crash test digital PDF content.")])
    res = ParserDispatcher().dispatch_file_bytes(pdf, filename="crash.pdf")
    assert res.status == "error"
    assert any("RuntimeError" in e for e in res.errors)


# ---------------------------------------------------------------------------
# 2. AI Ingestion Agent & Bounded Orchestration Tests (Mocked Gemini)
# ---------------------------------------------------------------------------


def test_ai_agent_valid_recommendation_and_reprocessing() -> None:
    pdf = _build_simple_pdf([_text_stream("Digital PDF accepted after one OCR retry.")])
    fake_gemini = _FakeGeminiClient(
        [
            SimpleNamespace(
                parsed=AgentRecommendation(
                    is_complete=False,
                    quality_assessment="Page 1 looks incomplete; run OCR.",
                    recommended_action="ocr_all_pages",
                )
            ),
            SimpleNamespace(
                parsed=AgentRecommendation(
                    is_complete=True,
                    quality_assessment="Extraction complete after OCR.",
                    recommended_action="accept",
                )
            ),
        ]
    )
    agent = AIIngestionAgent(api_key="test-key", genai_client=fake_gemini)
    orch = IngestionOrchestrator(agent=agent, max_retries=2)

    result = orch.ingest_file_bytes(pdf, filename="reprocess.pdf")
    assert result.agent_used is True
    assert result.attempts == 2
    assert len(result.assessments) == 2
    assert result.status == "success"


def test_invalid_ai_recommendation_is_rejected() -> None:
    agent = AIIngestionAgent(api_key="test-key")
    rec = agent.validate_recommendation(
        '{"is_complete": false, "quality_assessment": "bad", "recommended_action": "delete_s3_bucket"}'
    )
    assert rec.recommended_action == "flag_for_human_review"
    assert any("Invalid agent recommendation" in issue for issue in rec.unresolved_issues)


def test_retry_limits_prevent_infinite_loops() -> None:
    pdf = _build_simple_pdf([_text_stream("Loop guard test PDF content.")])
    # Agent keeps demanding ocr_all_pages forever
    fake_gemini = _FakeGeminiClient(
        [
            SimpleNamespace(
                parsed=AgentRecommendation(
                    is_complete=False,
                    quality_assessment="Still incomplete.",
                    recommended_action="ocr_all_pages",
                )
            )
        ]
    )
    agent = AIIngestionAgent(api_key="test-key", genai_client=fake_gemini)
    orch = IngestionOrchestrator(agent=agent, max_retries=1)

    result = orch.ingest_file_bytes(pdf, filename="loop.pdf")
    assert result.attempts == 2  # 1 initial + 1 bounded retry
    assert result.status == "needs_review"
    assert any("Retry limit (1) reached" in issue for issue in result.unresolved_issues)


def test_gemini_unavailable_fallback_works_independently() -> None:
    pdf = _build_simple_pdf([_text_stream("Deterministic fallback works without Gemini.")])
    agent = AIIngestionAgent(api_key="", genai_client=None)
    orch = IngestionOrchestrator(agent=agent)

    result = orch.ingest_file_bytes(pdf, filename="no_gemini.pdf")
    assert result.agent_available is False
    assert result.agent_used is False
    assert result.status == "success"
    assert "Deterministic fallback" in result.final_result.extracted_text


def test_end_to_end_ingestion_workflow_url() -> None:
    class _FakeCrawler:
        async def arun(self, url: str) -> object:
            return SimpleNamespace(
                success=True,
                markdown="# CBSE 2024 Sample Paper\n\nOfficial syllabus.",
                metadata={"title": "CBSE"},
                links={"internal": [], "external": []},
            )

    fake_gemini = _FakeGeminiClient(
        [
            SimpleNamespace(
                parsed=AgentRecommendation(
                    is_complete=True,
                    quality_assessment="Clean markdown extracted.",
                    recommended_action="accept",
                )
            )
        ]
    )
    orch = IngestionOrchestrator(
        agent=AIIngestionAgent(api_key="test-key", genai_client=fake_gemini)
    )
    result = orch.ingest_url("https://cbseacademic.nic.in/sample", crawler=_FakeCrawler())
    assert result.status == "success"
    assert result.agent_used is True
    assert result.final_result.route_taken == "website_collector"
