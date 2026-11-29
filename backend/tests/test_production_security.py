"""Security and production configuration tests for SEPP P0 hardening."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from app.core.config import get_settings
from app.main import app, create_app


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_admin_endpoints_fail_closed_when_key_unconfigured(monkeypatch: pytest.MonkeyPatch):
    """Admin endpoints must return 403 when ADMIN_API_KEY is not set."""
    monkeypatch.delenv("ADMIN_API_KEY", raising=False)
    get_settings.cache_clear()
    client = TestClient(app)

    assert client.get("/api/v1/crawler/portals").status_code == 403
    assert client.get("/api/v1/crawler/history").status_code == 403
    assert client.get("/api/v1/graph/validate").status_code == 403
    assert (
        client.post(
            "/api/v1/mock-tests/synthetic-twin",
            json={"stem": "test", "concept_name": "test", "subject": "Physics"},
        ).status_code
        == 403
    )


def test_admin_endpoints_enforce_x_admin_key(monkeypatch: pytest.MonkeyPatch):
    """Admin endpoints return 401 when header missing, 403 when invalid, 200 when valid."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-secret-admin-key")
    get_settings.cache_clear()
    client = TestClient(app)

    # Missing header -> 401
    assert client.get("/api/v1/crawler/portals").status_code == 401
    # Wrong key -> 403
    assert (
        client.get("/api/v1/crawler/portals", headers={"X-Admin-Key": "wrong-key"}).status_code
        == 403
    )
    # Valid key -> 200
    resp = client.get("/api/v1/crawler/portals", headers={"X-Admin-Key": "test-secret-admin-key"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


def test_student_endpoints_reject_missing_header_and_fail_closed_in_production(
    monkeypatch: pytest.MonkeyPatch,
):
    """Missing X-Student-Id must return 401; production mode must fail closed (401)."""
    client = TestClient(app)

    # Non-production: missing X-Student-Id must NOT bypass auth
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    assert client.get("/api/v1/students/student_123/diagnostics").status_code == 401

    # Production: unverified X-Student-Id is never accepted as proof of identity
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    resp = client.get(
        "/api/v1/students/student_123/diagnostics",
        headers={"X-Student-Id": "student_123"},
    )
    assert resp.status_code == 401
    assert "Supabase JWT" in resp.json()["detail"]


def test_cors_origin_regex_supports_vercel_deployments(monkeypatch: pytest.MonkeyPatch):
    """CORS_ORIGIN_REGEX allows Vercel preview/production origins while preserving localhost."""
    monkeypatch.setenv("CORS_ORIGIN_REGEX", r"^https://.*\.vercel\.app$")
    get_settings.cache_clear()
    test_app = create_app()
    client = TestClient(test_app)

    resp_vercel = client.get(
        "/api/v1/health",
        headers={"Origin": "https://sepp-dashboard-preview.vercel.app"},
    )
    assert resp_vercel.status_code == 200
    assert (
        resp_vercel.headers.get("access-control-allow-origin")
        == "https://sepp-dashboard-preview.vercel.app"
    )

    resp_local = client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173"},
    )
    assert resp_local.status_code == 200
    assert resp_local.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_mock_test_store_ttl_and_capacity():
    """InMemoryMockTestStore enforces 24h TTL on active sessions and bounded capacity."""
    from datetime import datetime, timedelta, timezone
    import uuid
    from app.schemas.mock_test import MockTestResultResponse
    from app.services.mock_test_service import (
        DEFAULT_MAX_SESSIONS,
        DEFAULT_SESSION_TTL_SECONDS,
        InMemoryMockTestStore,
        MockTestSessionState,
    )

    assert DEFAULT_SESSION_TTL_SECONDS == 24 * 60 * 60
    assert DEFAULT_MAX_SESSIONS == 500

    store = InMemoryMockTestStore(ttl_seconds=3600, max_sessions=2)
    now = datetime.now(timezone.utc)

    def _make_state(started_at: datetime, completed: bool = False) -> MockTestSessionState:
        tid = uuid.uuid4()
        res = (
            MockTestResultResponse(
                test_id=tid,
                subject="Physics",
                submitted_at=now,
                total_questions=1,
                attempted_count=1,
                correct_count=1,
                incorrect_count=0,
                unanswered_count=0,
                score=4.0,
                max_score=4.0,
                accuracy_percent=100.0,
            )
            if completed
            else None
        )
        return MockTestSessionState(
            test_id=tid,
            subject="Physics",
            chapter=None,
            requested_question_count=1,
            duration_seconds=600,
            started_at=started_at,
            notice=None,
            questions=(),
            result=res,
        )

    # 1. Expired active session is automatically evicted on get()
    expired_active = _make_state(now - timedelta(hours=2), completed=False)
    store.save(expired_active)
    assert store.get(expired_active.test_id) is None

    # 2. Completed session older than TTL is NOT expired; capacity evicts active before completed
    old_completed = _make_state(now - timedelta(hours=5), completed=True)
    active_1 = _make_state(now, completed=False)
    active_2 = _make_state(now, completed=False)
    store.save(old_completed)
    store.save(active_1)
    store.save(active_2)  # Exceeds max_sessions=2 -> should evict active_1, keep old_completed & active_2

    assert store.get(old_completed.test_id) is not None
    assert store.get(active_1.test_id) is None
    assert store.get(active_2.test_id) is not None


def test_graph_concept_questions_defaults_to_only_verified():
    """GET /api/v1/graph/concept/{id}/questions must default only_verified to True."""
    import inspect
    from app.api.v1.knowledge_graph import get_questions_testing_concept

    sig = inspect.signature(get_questions_testing_concept)
    param = sig.parameters["only_verified"]
    assert param.default.default is True


def test_production_startup_requires_supabase_db_uri(monkeypatch: pytest.MonkeyPatch):
    """Production startup fails fast when SUPABASE_DB_URI is missing; dev mode still starts."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_DB_URI", "")
    get_settings.cache_clear()

    with pytest.raises(RuntimeError, match="SUPABASE_DB_URI must be configured"):
        with TestClient(app):
            pass

    # Local development mode preserves startup without failing
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SUPABASE_DB_URI", "")
    get_settings.cache_clear()
    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
