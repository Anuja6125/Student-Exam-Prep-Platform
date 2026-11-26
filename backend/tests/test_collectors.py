"""Unit tests for Phase 9 Website, ZIP, and YouTube collectors."""

from io import BytesIO
from types import SimpleNamespace
import zipfile

from app.ingestion.collectors import (
    WebsiteCollector,
    YouTubeTranscriptCollector,
    ZipCollector,
    extract_youtube_video_id,
)

# Minimal valid file payloads for ZIP tests
SAMPLE_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
    b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
    b"%%EOF\n"
)

SAMPLE_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)

SAMPLE_ELF = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 56


def _build_zip(entries: dict[str, bytes]) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Website Collector Tests (Mocked Crawl4AI)
# ---------------------------------------------------------------------------


class _FakeCrawler:
    def __init__(self, responses: dict[str, object]) -> None:
        self._responses = responses

    async def arun(self, url: str) -> object:
        resp = self._responses.get(url)
        if isinstance(resp, Exception):
            raise resp
        return resp


def test_website_valid_static_page() -> None:
    fake = _FakeCrawler(
        {
            "https://nta.ac.in/jee-main": SimpleNamespace(
                success=True,
                markdown="# JEE Main 2024\n\n## Physics Syllabus\nOfficial notice.",
                metadata={"title": "NTA JEE Main"},
                links={
                    "internal": [{"href": "/jee-main/papers"}],
                    "external": [{"href": "https://other-site.com/ads"}],
                },
            )
        }
    )
    collector = WebsiteCollector(max_depth=0, max_pages=5)
    result = collector.collect_sync("https://nta.ac.in/jee-main", crawler=fake)
    assert result.status == "success"
    assert result.page_count == 1
    assert result.pages[0].title == "NTA JEE Main"
    assert "JEE Main 2024" in result.pages[0].headings
    # External domain link must be excluded by default domain restriction
    assert "https://nta.ac.in/jee-main/papers" in result.pages[0].links
    assert all("other-site.com" not in link for link in result.pages[0].links)


def test_website_js_rendered_page() -> None:
    fake = _FakeCrawler(
        {
            "https://app.examportal.in/papers": SimpleNamespace(
                success=True,
                markdown="# Dynamically Rendered Question Bank\n\nLoaded via SPA hydration.",
                metadata={"title": "Exam Portal SPA", "rendered_js": True},
                links={"internal": [], "external": []},
            )
        }
    )
    result = WebsiteCollector().collect_sync("https://app.examportal.in/papers", crawler=fake)
    assert result.status == "success"
    assert "SPA hydration" in result.pages[0].markdown


def test_website_invalid_url() -> None:
    result = WebsiteCollector().collect_sync("not-a-valid-url")
    assert result.status == "invalid"
    assert len(result.errors) > 0


def test_website_unreachable_url() -> None:
    fake = _FakeCrawler(
        {
            "https://down.example.com/": SimpleNamespace(
                success=False, error_message="Connection timed out"
            )
        }
    )
    result = WebsiteCollector().collect_sync("https://down.example.com/", crawler=fake)
    assert result.status == "error"
    assert any("timed out" in e.lower() for e in result.errors)


def test_website_domain_restriction_blocks_unpermitted_domain() -> None:
    collector = WebsiteCollector(allowed_domains=["nta.ac.in"])
    result = collector.collect_sync("https://unauthorized.example.com/page")
    assert result.status == "invalid"
    assert any("outside permitted domains" in e.lower() for e in result.errors)


# ---------------------------------------------------------------------------
# ZIP Collector Tests (Real zipfile + Magika)
# ---------------------------------------------------------------------------


def test_zip_with_pdfs_and_images() -> None:
    zbytes = _build_zip(
        {
            "2024/jee_paper.pdf": SAMPLE_PDF,
            "2024/diagrams/q1.png": SAMPLE_PNG,
            "2024/copy/jee_paper.pdf": SAMPLE_PDF,  # duplicate filename test
        }
    )
    result = ZipCollector().collect_bytes(zbytes, filename="jee_bundle.zip")
    assert result.status == "success"
    assert len(result.extracted_entries) == 3
    types = {e.detected_file_type for e in result.extracted_entries}
    assert types == {"pdf", "png"}
    assert "jee_paper.pdf" in result.duplicate_filenames
    assert all(e.content_bytes is not None for e in result.extracted_entries)


def test_zip_empty_archive() -> None:
    zbytes = _build_zip({})
    result = ZipCollector().collect_bytes(zbytes, filename="empty.zip")
    assert result.status == "empty"
    assert result.total_entries == 0


def test_zip_corrupted_archive() -> None:
    result = ZipCollector().collect_bytes(b"PK\x03\x04CORRUPT_ZIP_DATA", filename="bad.zip")
    assert result.status == "invalid"
    assert len(result.errors) > 0


def test_zip_slip_path_traversal_rejected() -> None:
    zbytes = _build_zip(
        {
            "../../etc/passwd.pdf": SAMPLE_PDF,
            "C:/Windows/evil.pdf": SAMPLE_PDF,
            "safe/legit.pdf": SAMPLE_PDF,
        }
    )
    result = ZipCollector().collect_bytes(zbytes, filename="traversal.zip")
    assert result.status == "partial"
    assert len(result.extracted_entries) == 1
    assert result.extracted_entries[0].archive_path == "safe/legit.pdf"
    assert any("ZIP Slip" in err for err in result.errors)


def test_zip_unsupported_file_types_skipped() -> None:
    zbytes = _build_zip(
        {
            "malware.bin": SAMPLE_ELF,
            "valid.pdf": SAMPLE_PDF,
        }
    )
    result = ZipCollector().collect_bytes(zbytes, filename="mixed.zip")
    assert result.status == "partial"
    assert len(result.extracted_entries) == 1
    assert "malware.bin" in result.skipped_entries


def test_zip_oversized_archive_rejected() -> None:
    zbytes = _build_zip({"paper.pdf": SAMPLE_PDF})
    collector = ZipCollector(max_archive_size_bytes=10)
    result = collector.collect_bytes(zbytes, filename="huge.zip")
    assert result.status == "invalid"
    assert any("exceeds maximum" in e.lower() for e in result.errors)


# ---------------------------------------------------------------------------
# YouTube Transcript Collector Tests (Mocked youtube-transcript-api)
# ---------------------------------------------------------------------------


class TranscriptsDisabled(Exception):
    pass


class NoTranscriptFound(Exception):
    pass


class _FakeTranscript:
    def __init__(self, lang: str, code: str, is_gen: bool, segments: list[dict]) -> None:
        self.language = lang
        self.language_code = code
        self.is_generated = is_gen
        self._segments = segments

    def fetch(self) -> list[dict]:
        return self._segments


class _FakeTranscriptList:
    def __init__(self, transcripts: dict[str, _FakeTranscript]) -> None:
        self._transcripts = transcripts

    def find_transcript(self, languages: list[str]) -> _FakeTranscript:
        for lang in languages:
            if lang in self._transcripts:
                return self._transcripts[lang]
        raise NoTranscriptFound(f"No transcript for {languages}")


class _FakeYouTubeAPI:
    def __init__(self, behavior: object) -> None:
        self._behavior = behavior

    def list(self, video_id: str) -> object:
        if isinstance(self._behavior, Exception):
            raise self._behavior
        return self._behavior


def test_youtube_valid_video_with_captions() -> None:
    fake_list = _FakeTranscriptList(
        {
            "en": _FakeTranscript(
                "English",
                "en",
                False,
                [
                    {"text": "Welcome to UPSC Polity revision.", "start": 0.0, "duration": 3.5},
                    {"text": "Today we cover Article 110 Money Bills.", "start": 3.5, "duration": 4.2},
                ],
            )
        }
    )
    collector = YouTubeTranscriptCollector(api_client=_FakeYouTubeAPI(fake_list))
    result = collector.collect(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        languages=["en"],
        video_title="UPSC Polity Article 110",
    )
    assert result.status == "success"
    assert result.video_id == "dQw4w9WgXcQ"
    assert result.language_code == "en"
    assert result.is_generated is False
    assert len(result.segments) == 2
    assert "Article 110" in result.full_transcript


def test_youtube_unavailable_captions() -> None:
    collector = YouTubeTranscriptCollector(api_client=_FakeYouTubeAPI(TranscriptsDisabled()))
    result = collector.collect("https://youtu.be/dQw4w9WgXcQ")
    assert result.status == "empty"
    assert result.video_id == "dQw4w9WgXcQ"
    assert any("disabled or unavailable" in w.lower() for w in result.warnings)


def test_youtube_invalid_video_url() -> None:
    assert extract_youtube_video_id("https://example.com/not-youtube") is None
    result = YouTubeTranscriptCollector().collect("https://example.com/not-youtube")
    assert result.status == "invalid"
    assert len(result.errors) > 0


def test_youtube_unsupported_language() -> None:
    fake_list = _FakeTranscriptList(
        {"en": _FakeTranscript("English", "en", True, [{"text": "Hello", "start": 0.0, "duration": 1.0}])}
    )
    collector = YouTubeTranscriptCollector(api_client=_FakeYouTubeAPI(fake_list))
    result = collector.collect("dQw4w9WgXcQ", languages=["ta"])
    assert result.status == "empty"
    assert any("NoTranscriptFound" in e for e in result.errors)


def test_youtube_retrieval_failure() -> None:
    collector = YouTubeTranscriptCollector(api_client=_FakeYouTubeAPI(RuntimeError("Network error")))
    result = collector.collect("dQw4w9WgXcQ")
    assert result.status == "error"
    assert any("RuntimeError" in e for e in result.errors)
