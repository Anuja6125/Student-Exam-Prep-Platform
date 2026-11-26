"""YouTube transcript collector using youtube-transcript-api (no paid API key)."""

from importlib.metadata import PackageNotFoundError, version as pkg_version
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.core.logging import get_logger
from app.ingestion.collectors.schemas import (
    CollectorProvenance,
    TranscriptSegment,
    YouTubeCollectionResult,
)

logger = get_logger(__name__)

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def _get_yt_api_version() -> str:
    try:
        return pkg_version("youtube-transcript-api")
    except PackageNotFoundError:
        return "unknown"


def extract_youtube_video_id(source: str) -> str | None:
    """Extract an 11-character YouTube video ID from a URL or raw ID."""
    raw = (source or "").strip()
    if not raw:
        return None
    if _VIDEO_ID_RE.match(raw):
        return raw

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host in {"youtu.be", "www.youtu.be"}:
        candidate = parsed.path.lstrip("/").split("/")[0]
        return candidate if _VIDEO_ID_RE.match(candidate) else None

    if host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            vid = parse_qs(parsed.query).get("v", [None])[0]
            return vid if vid and _VIDEO_ID_RE.match(vid) else None
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live", "v"}:
            return parts[1] if _VIDEO_ID_RE.match(parts[1]) else None

    return None


class YouTubeTranscriptCollector:
    """Retrieves timestamped YouTube captions without downloading video or audio."""

    def __init__(self, api_client: Any | None = None) -> None:
        self._api_client = api_client
        self.collector_version = _get_yt_api_version()

    def _list_transcripts(self, video_id: str) -> Any:
        if self._api_client is not None:
            if hasattr(self._api_client, "list"):
                return self._api_client.list(video_id)
            return self._api_client.list_transcripts(video_id)

        from youtube_transcript_api import YouTubeTranscriptApi

        # Support both youtube-transcript-api v1.x instance API and v0.6.x class API
        if hasattr(YouTubeTranscriptApi, "list"):
            return YouTubeTranscriptApi().list(video_id)
        return YouTubeTranscriptApi.list_transcripts(video_id)

    def collect(
        self,
        source: str,
        languages: list[str] | None = None,
        video_title: str | None = None,
    ) -> YouTubeCollectionResult:
        """Retrieve captions for a YouTube URL or video ID."""
        clean_source = (source or "").strip()
        video_id = extract_youtube_video_id(clean_source)
        provenance = CollectorProvenance(
            collector_name="youtube_transcript_collector",
            collector_version=self.collector_version,
            source_locator=video_id or clean_source or "invalid-source",
        )

        if not video_id:
            return YouTubeCollectionResult(
                original_source=clean_source,
                video_id=None,
                status="invalid",
                errors=["Invalid YouTube URL or video ID."],
                provenance=provenance,
            )

        preferred_langs = languages or ["en", "hi"]
        warnings: list[str] = []

        try:
            transcript_list = self._list_transcripts(video_id)
            transcript = transcript_list.find_transcript(preferred_langs)
            fetched = transcript.fetch()
        except Exception as exc:
            exc_name = exc.__class__.__name__
            if exc_name in {"TranscriptsDisabled", "NoTranscriptAvailable"}:
                return YouTubeCollectionResult(
                    original_source=clean_source,
                    video_id=video_id,
                    video_title=video_title,
                    status="empty",
                    warnings=["Captions are disabled or unavailable for this video."],
                    errors=[f"{exc_name}: Captions unavailable."],
                    provenance=provenance,
                )
            if exc_name == "NoTranscriptFound":
                return YouTubeCollectionResult(
                    original_source=clean_source,
                    video_id=video_id,
                    video_title=video_title,
                    status="empty",
                    warnings=[f"No transcript found for requested languages: {preferred_langs}."],
                    errors=[f"{exc_name}: Requested language(s) not available."],
                    provenance=provenance,
                )
            return YouTubeCollectionResult(
                original_source=clean_source,
                video_id=video_id,
                video_title=video_title,
                status="error",
                errors=[f"Transcript retrieval failed: {exc_name}"],
                provenance=provenance,
            )

        segments: list[TranscriptSegment] = []
        for item in fetched:
            if isinstance(item, dict):
                text = str(item.get("text", "")).strip()
                start = float(item.get("start", 0.0))
                duration = float(item.get("duration", 0.0))
            else:
                text = str(getattr(item, "text", "")).strip()
                start = float(getattr(item, "start", 0.0))
                duration = float(getattr(item, "duration", 0.0))
            if text:
                segments.append(
                    TranscriptSegment(
                        text=text,
                        start_seconds=start,
                        duration_seconds=duration,
                    )
                )

        full_text = " ".join(seg.text for seg in segments).strip()
        if not segments:
            warnings.append("Transcript returned no text segments.")

        return YouTubeCollectionResult(
            original_source=clean_source,
            video_id=video_id,
            video_title=video_title,
            language=getattr(transcript, "language", None),
            language_code=getattr(transcript, "language_code", None),
            is_generated=getattr(transcript, "is_generated", None),
            full_transcript=full_text,
            segments=segments,
            status="success" if segments else "empty",
            warnings=warnings,
            errors=[],
            provenance=provenance,
        )
