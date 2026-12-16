# SEPP — Comprehensive Backend Engineering Audit

**Audit Mode:** Read-Only (no repository files modified, no schemas altered, no secrets exposed)  
**Repository:** `c:\SEPP` (`backend/`, `Student-Exam-Prep-Platform/`, `terraform/`, `pyqs-main/`)

---

## A. Executive Summary

The SEPP backend is a **FastAPI + SQLAlchemy 2.0 + Supabase PostgreSQL + AWS S3** application that has completed **Phase 1** (Data Lake, Crawlers, Multimodal Extraction, Critic Verification) and **Phase 2** (5-Year Trend Intelligence, NetworkX Knowledge Graph, Dynamic Mock Generation, Student Telemetry & Longitudinal Memory) at an MVP level.

- **Strengths:** Clean modular separation (`api/v1/`, `services/`, `models/`, `schemas/`, `ingestion/`), PgBouncer-compatible PostgreSQL pooling, P0/P1 production hardening (`requirements-prod.txt` with `./pyqs-main`, `ADMIN_API_KEY`, fail-closed student auth in production, `CORS_ORIGIN_REGEX`, 24h TTL / 500-session cap on `InMemoryMockTestStore`, and startup `SUPABASE_DB_URI` check).
- **Primary Gaps for Multi-Platform Production:** No Supabase Auth JWT verification yet (student endpoints fail closed with `401` in `APP_ENV=production`), `InMemoryMockTestStore` is process-local (forces `--workers 1` on Render), and Phase 3/4 RFP capabilities (LangGraph Orchestrator, Socratic AI Tutor, Predictive AIR Engine, Redis caching, Vector DB/Graph-RAG, Offline Sync APIs, FinOps, DPDP audit) are not yet implemented.

---

## B. Actual Repository Architecture

- **Application Entry Point:** [backend/app/main.py](file:///c:/SEPP/backend/app/main.py) (`create_app()`, `app`, `lifespan` with production `SUPABASE_DB_URI` validation).
- **Configuration Management:** [backend/app/core/config.py](file:///c:/SEPP/backend/app/core/config.py) (`Settings` via `pydantic-settings`, loading `.env` from root and `backend/`).
- **API Route Organization:** [backend/app/api/v1/router.py](file:///c:/SEPP/backend/app/api/v1/router.py) aggregates:
  - `health.py`, `analytics.py`, `mock_tests.py`, `crawler.py`, `knowledge_graph.py`, `students.py`.
- **Database & Session Management:** [backend/app/db/session.py](file:///c:/SEPP/backend/app/db/session.py) (`get_engine()`, `get_session_factory()`, `get_db()` with `pool_pre_ping=True`, `pool_size=5`, `max_overflow=10`, `prepare_threshold=None` for PgBouncer).
- **Dependency Injection:** [backend/app/api/deps.py](file:///c:/SEPP/backend/app/api/deps.py) (`get_db`, `get_s3_client`, `require_admin_api_key`).
- **Logging:** [backend/app/core/logging.py](file:///c:/SEPP/backend/app/core/logging.py) (`setup_logging`, `get_logger`).
- **Dependencies:**
  - Full/Dev: [backend/requirements.txt](file:///c:/SEPP/backend/requirements.txt) (includes `paddlepaddle`, `paddleocr`, `docling`, `crawl4ai`, `magika`, `pymupdf`, `google-genai`).
  - Production (Render): [backend/requirements-prod.txt](file:///c:/SEPP/backend/requirements-prod.txt) (lean web API deps + `networkx` + `./pyqs-main`).
- **Infrastructure & Frontend:** `terraform/main.tf` (AWS S3 data lake), `Student-Exam-Prep-Platform/` (React 19 + Vite 6 + Capacitor 8.6.3 Android).

---

## C. Database and Migration Audit

- **ORM Models:**
  - [backend/app/models/exam_data.py](file:///c:/SEPP/backend/app/models/exam_data.py) (`exam_data` schema): `ExamCategory`, `Exam`, `ExamSession`, `Subject`, `Chapter`, `Topic`, `MicroConcept`, `ExamPaper`, `PaperSection`, `SharedContext`, `Question`, `QuestionOption`, `PaperQuestion`, `QuestionExplanation`, `AnswerKey`, `AnswerKeyEntry`, `QuestionMicroConcept`, `ConceptRelationship`, `TopicRelationship`.
  - [backend/app/models/storage.py](file:///c:/SEPP/backend/app/models/storage.py) (`archive_storage` schema): `StorageSource`, `StoredFile`.
  - [backend/app/models/student_memory.py](file:///c:/SEPP/backend/app/models/student_memory.py) (`exam_data` schema): `StudentProfile`, `StudentTestAttempt`, `StudentQuestionAttempt`, `StudentConceptMastery`.
- **Alembic Status:** [backend/alembic/versions/0001_initial_storage_and_exam_data.py](file:///c:/SEPP/backend/alembic/versions/0001_initial_storage_and_exam_data.py) only calls `Base.metadata.create_all(bind=bind)`. Incremental schema changes (`concept_relationships`, `student_*` tables) were applied via `create_all`, not tracked as separate Alembic revisions.
- **Session Persistence Gap:** Mock-test sessions live in `InMemoryMockTestStore` ([mock_test_service.py](file:///c:/SEPP/backend/app/services/mock_test_service.py)), not in PostgreSQL or Redis.

---

## D. Authentication and Security Audit

- **Admin Endpoints (`X-Admin-Key`):** Protected via `require_admin_api_key` ([deps.py](file:///c:/SEPP/backend/app/api/deps.py)) using `secrets.compare_digest`. Fails closed (`403`) if `ADMIN_API_KEY` is unset, `401` if header missing, `403` if invalid.
- **Student Endpoints (`/api/v1/students/*`):** [students.py](file:///c:/SEPP/backend/app/api/v1/students.py) fails closed (`401`) when `APP_ENV=production` until Supabase Auth JWT verification is implemented. In non-production, `X-Student-Id` is required (`401` if missing, `403` on mismatch).
- **CORS:** Configured in [config.py](file:///c:/SEPP/backend/app/core/config.py) and [main.py](file:///c:/SEPP/backend/app/main.py) supporting `CORS_ORIGINS` and `CORS_ORIGIN_REGEX`.
- **Rate Limiting:** None implemented at FastAPI/middleware level (relies on Render/Cloudflare edge).

---

## E. API Endpoint Inventory

| Method | Route | Purpose | Auth | Service | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Service health check | Public | `config.get_settings` | Implemented |
| `GET` | `/api/v1/analytics/overview` | Ingested counts & years | Public | `AnalyticsDashboardService` | Implemented |
| `GET` | `/api/v1/analytics/subjects` | Subject distribution | Public | `AnalyticsDashboardService` | Implemented |
| `GET` | `/api/v1/analytics/chapters` | Chapter distribution | Public | `AnalyticsDashboardService` | Implemented |
| `GET` | `/api/v1/analytics/concepts` | Micro-concept distribution | Public | `AnalyticsDashboardService` | Implemented |
| `GET` | `/api/v1/analytics/trends` | 5-year historical trends | Public | `AnalyticsDashboardService` | Implemented |
| `GET` | `/api/v1/graph/overview` | Graph node/edge counts | Public | `KnowledgeGraphService` | Implemented |
| `GET` | `/api/v1/graph/chapter/{id}/concepts` | Concepts in chapter | Public | `KnowledgeGraphService` | Implemented |
| `GET` | `/api/v1/graph/concept/{id}/prerequisites` | Prerequisite DAG | Public | `KnowledgeGraphService` | Implemented |
| `GET` | `/api/v1/graph/concept/{id}/questions` | Questions (`only_verified=True`) | Public | `KnowledgeGraphService` | Implemented |
| `GET` | `/api/v1/graph/topics/interconnected` | Cross-topic bridges | Public | `KnowledgeGraphService` | Implemented |
| `GET` | `/api/v1/graph/revision-path` | Topological revision path | Public | `KnowledgeGraphService` | Implemented |
| `GET` | `/api/v1/graph/validate` | DAG integrity check | `X-Admin-Key` | `KnowledgeGraphService` | Implemented |
| `GET` | `/api/v1/mock-tests/blueprints` | List exam blueprints | Public | `blueprint_service` | Implemented |
| `GET` | `/api/v1/mock-tests/available` | Eligible question counts | Public | `MockTestService` | Implemented |
| `POST` | `/api/v1/mock-tests/generate` | Generate subject/chapter mock | Public | `MockTestService` | Implemented |
| `POST` | `/api/v1/mock-tests/generate-blueprint` | Generate blueprint mock | Public | `MockTestService` | Implemented |
| `POST` | `/api/v1/mock-tests/adaptive-quiz` | Prerequisite adaptive quiz | Public | `AdaptiveQuizService` | Implemented |
| `POST` | `/api/v1/mock-tests/synthetic-twin` | Critic-gated twin question | `X-Admin-Key` | `SyntheticTwinGenerator` | Implemented |
| `GET` | `/api/v1/mock-tests/{test_id}` | Fetch test (answers stripped) | Public | `MockTestService` | Implemented |
| `POST` | `/api/v1/mock-tests/{test_id}/submit` | Grade & record telemetry | Public | `MockTestService` + `TelemetryService` | Implemented |
| `GET` | `/api/v1/mock-tests/{test_id}/results` | Fetch submitted results | Public | `MockTestService` | Implemented |
| `GET` | `/api/v1/crawler/portals` | List portal adapters | `X-Admin-Key` | `PORTAL_ADAPTERS` | Implemented |
| `POST` | `/api/v1/crawler/trigger` | Trigger crawl job | `X-Admin-Key` | `AutomatedWebCrawlerService` | Implemented |
| `GET` | `/api/v1/crawler/history` | Crawl job history | `X-Admin-Key` | `AutomatedWebCrawlerService` | Implemented |
| `GET` | `/api/v1/students/{id}/profile` | Longitudinal memory profile | Fail-closed (Prod) | `TelemetryService` | Implemented (Needs JWT) |
| `GET` | `/api/v1/students/{id}/diagnostics` | Observable diagnostics | Fail-closed (Prod) | `TelemetryService` | Implemented (Needs JWT) |
| `GET` | `/api/v1/students/{id}/recommendations` | KG remediation recs | Fail-closed (Prod) | `TelemetryService` | Implemented (Needs JWT) |
| `GET` | `/api/v1/students/{id}/history` | Immutable attempt history | Fail-closed (Prod) | `TelemetryService` | Implemented (Needs JWT) |
| `POST` | `/api/v1/students/{id}/telemetry` | Idempotent telemetry ingest | Fail-closed (Prod) | `TelemetryService` | Implemented (Needs JWT) |

---

## F. AI Services and Agent Audit

- **Crawlers (`backend/app/ingestion/crawler/`):** Deterministic HTTP + BeautifulSoup adapters for NTA JEE, NEET, UPSC, CBSE. Connected to `/api/v1/crawler/*`. Tested.
- **PDF/OCR Extraction (`backend/app/ingestion/extraction/`, `parsers/`):** PyMuPDF + PaddleOCR + Docling fallback. Offline/CLI/crawler triggered.
- **Critic/Solver Agent (`backend/app/ingestion/critic/critic_agent.py`):** Supports `local` deterministic solver and `gemini` LLM blind solving. Connected to `SyntheticTwinGenerator`. Tested.
- **Trend & Archetype (`trend_analysis_service.py`, `archetype_classifier.py`, `trend_intelligence.py`):** Deterministic SQL/Python + `pyqs` analysis. Connected to `/api/v1/analytics/*`. Tested.
- **Knowledge Graph (`knowledge_graph_service.py`):** In-memory NetworkX DAG built from PostgreSQL. Connected to `/api/v1/graph/*`. Tested.
- **Mock & Synthetic Twin (`mock_test_service.py`, `synthetic_twin_generator.py`):** Deterministic blueprint assembly + Critic-gated twin generation. Connected to `/api/v1/mock-tests/*`. Tested.
- **Telemetry & Error Classifier (`telemetry_service.py`, `error_classifier.py`):** Deterministic 6-category error classification + mastery/decay tracking. Connected to `/api/v1/students/*`. Tested.

---

## G. Testing and Reliability Audit

- **Test Suite:** 170+ tests across `backend/tests/` (`test_production_security.py`, `test_student_telemetry_and_memory.py`, `test_dynamic_mock_generation.py`, `test_mock_test_api.py`, `test_knowledge_graph.py`, `test_analytics_api.py`, `test_automated_web_crawler.py`, etc.).
- **Known Test Debt:** 5 tests in `test_phase14_db_mapping_and_loading.py` fail against a populated Supabase DB because they call `.scalar_one()` assuming an empty `questions` table.
- **Concurrency:** `InMemoryMockTestStore` is thread-safe (`threading.Lock`) with 24h TTL and 500-session cap, but **not** multi-process safe (`--workers > 1` will cause 404s).

---

## H. Cross-Platform Readiness

- **Supported Today:** Consistent JSON REST contracts over HTTPS; works for Web (Vercel) and Android (Capacitor 8.6.3).
- **Gaps for Web + Android + iOS + Win/Mac:** No shared Supabase Auth JWT yet, no persistent cross-device mock-test sessions (PostgreSQL/Redis), no offline-first sync endpoints (delta sync / conflict resolution), no WebSocket/SSE streaming for live timers or Socratic Tutor.

---

## I. RFP Compliance Matrix

- **Phase 1 & 2:** Core engines implemented at MVP level (10-year bulk backfill for NEET/UPSC/CBSE still pending).
- **Phase 3:** Web + Android wrapper built; missing iOS, Desktop, Socratic Tutor, Scientific Calculator, Offline Sync.
- **Phase 4:** Not started (LangGraph Orchestrator, Predictive AIR, Vector DB/Graph-RAG, Redis semantic cache, LLM FinOps, K8s/KEDA load testing, DPDP Act 2023 audit).

---

## J. Critical Bugs and Technical Debt

1. **P0:** Student endpoints (`/api/v1/students/*`) cannot be used in production until Supabase Auth JWT verification replaces `X-Student-Id`.
2. **P1:** `InMemoryMockTestStore` prevents horizontal scaling (`--workers > 1`).
3. **P1:** Alembic migration history is out of sync with `create_all` tables (`student_*`, `concept_relationships`).
4. **P2:** `test_phase14_db_mapping_and_loading.py` lacks isolated transaction/filter fixtures.

---

## K. Prioritized Development Roadmap (Top 10 Next Actions)

1. **P0 — Integrate Supabase Auth JWT Verification:** Replace `X-Student-Id` in `backend/app/api/v1/students.py` with cryptographic JWT verification.
2. **P1 — Externalize `InMemoryMockTestStore`:** Persist active mock-test sessions in Supabase PostgreSQL or Redis to enable `--workers > 1` and cross-device resume.
3. **P1 — Generate Alembic Baseline Migration:** Capture all `exam_data` and `archive_storage` tables cleanly in `backend/alembic/versions/`.
4. **P1 — Add API Rate Limiting:** Add `slowapi` or edge rate limiting on `/mock-tests/generate` and auth endpoints.
5. **P2 — Build Socratic AI Tutor (Streaming):** Implement WebSocket/SSE doubt-solving endpoint with PII anonymization.
6. **P2 — Offline-First Sync APIs:** Add bundle download & idempotent offline telemetry sync endpoints for mobile/desktop.
7. **P2 — Vector Store / Graph-RAG:** Add `pgvector` embeddings for semantic question search and on-demand NLP drills.
8. **P2 — Predictive AIR & Percentile Engine:** Implement cohort benchmarking against historical cutoff data.
9. **P3 — Redis Semantic Caching & FinOps:** Cache LLM/Critic responses and track token/cost-per-student metrics.
10. **P3 — Load Testing & DPDP Security Audit:** Run k6/Locust load tests and complete India DPDP Act 2023 compliance review.
