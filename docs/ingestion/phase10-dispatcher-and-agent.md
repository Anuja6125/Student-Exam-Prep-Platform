# SEPP — Phase 10: Parser Dispatcher & AI Ingestion Agent

## 1. Architecture Overview

Phase 10 connects all existing deterministic ingestion components (Magika, Docling, PaddleOCR, Website/ZIP/YouTube Collectors) behind a central **Parser Dispatcher**, paired with a strictly bounded **AI Ingestion Agent** (Google Gemini) for extraction quality assessment and reprocessing recommendations.

```mermaid
flowchart TD
    Input["File Bytes or URL"] --> Orch["IngestionOrchestrator (Bounded Retries)"]
    Orch --> Disp["ParserDispatcher (Deterministic)"]
    Disp -->|"File"| Magika["Google Magika (Phase 6)"]
    Magika -->|"PDF"| Hybrid["Docling + Selective PaddleOCR (Phases 7-8)"]
    Magika -->|"PNG / JPEG"| OCR["PaddleOCR (Phase 8)"]
    Magika -->|"ZIP"| Zip["ZipCollector (Phase 9) -> Recursive Dispatch"]
    Disp -->|"YouTube URL"| YT["YouTubeTranscriptCollector (Phase 9)"]
    Disp -->|"Website URL"| Web["WebsiteCollector / Crawl4AI (Phase 9)"]
    Disp -->|"DispatchedResourceResult"| Agent["AIIngestionAgent (Gemini Structured Output)"]
    Agent -->|"Validated Permitted Action"| Orch
```

## 2. Deterministic Routing Rules (`app/ingestion/dispatcher/`)

| Input | Detected By | Routed Component |
| :--- | :--- | :--- |
| Digital PDF | Magika (`pdf`) + Docling | `DoclingPDFParser` (`docling_pdf`) |
| Scanned PDF | Magika (`pdf`) + Docling (`needs_ocr`) | `PaddleOCRParser` (`paddleocr_pdf`) |
| Mixed PDF | Magika (`pdf`) + Docling (`partial_needs_ocr`) | Docling + selective PaddleOCR (`hybrid_pdf`) |
| PNG / JPEG Image | Magika (`png`/`jpeg`) | `PaddleOCRParser` (`paddleocr_image`) |
| ZIP Archive | Magika (`zip`) | `ZipCollector` + recursive child dispatch with SHA-256 dedup |
| YouTube URL | `extract_youtube_video_id` | `YouTubeTranscriptCollector` (`youtube_collector`) |
| Website URL | HTTP/HTTPS validation | `WebsiteCollector` / Crawl4AI (`website_collector`) |

## 3. AI Ingestion Agent Responsibilities & Boundaries (`app/ingestion/agents/`)

- **Responsibilities:** Inspects extraction metadata/text previews, assesses completeness, recommends a **permitted** reprocessing strategy (`accept`, `ocr_flagged_pages`, `ocr_all_pages`, `ocr_with_language`, `flag_for_human_review`), and reports unresolved issues.
- **Strict Boundaries:** Never replaces Magika, never executes arbitrary parser code directly, never generates SEPP questions, never verifies answers, never writes to PostgreSQL, and never uploads to S3.
- **Bounded Retries:** `IngestionOrchestrator` enforces `max_retries` (default `2`, configurable via `INGESTION_MAX_RETRIES`) to prevent infinite loops.
- **Graceful Fallback:** If `GEMINI_API_KEY` is missing or Gemini fails, `IngestionOrchestrator` returns the deterministic `ParserDispatcher` result with `agent_available=False` / `agent_used=False`.

## 4. Configuration & Gemini Setup

Environment variables in `.env` (loaded via `app/core/config.py`):
- `GEMINI_API_KEY` — Google AI Studio API key (optional; deterministic dispatcher works without it).
- `GEMINI_MODEL` — Defaults to `gemini-2.0-flash`.
- `INGESTION_MAX_RETRIES` — Maximum bounded reprocessing retries (default `2`).

## 5. Error Handling & Testing

- Partial ZIP failures preserve all successfully extracted children without discarding valid results.
- Invalid AI recommendations (unpermitted actions or malformed JSON) are rejected by `AIIngestionAgent.validate_recommendation()` and converted to `flag_for_human_review`.
- Run all Phase 10 tests (mocked Gemini, zero paid API calls):
  ```powershell
  cd backend
  .\.venv\Scripts\pytest.exe -v tests/test_phase10_dispatcher_and_agent.py
  ```
