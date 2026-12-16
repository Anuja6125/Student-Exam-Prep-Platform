"""Comprehensive tests for Supabase Auth JWT verification (JWKS RS256 + HS256)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any
from unittest.mock import MagicMock

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.security import get_jwt_verifier
from app.main import app


def _generate_rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    jwk_dict = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public_key))
    jwk_dict["kid"] = "test-kid-1"
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return private_key, jwk_dict


@pytest.fixture(autouse=True)
def _reset_auth_state(monkeypatch: pytest.MonkeyPatch):
    get_settings.cache_clear()
    get_jwt_verifier().clear_cache()
    monkeypatch.setenv("SUPABASE_URL", "https://example-project.supabase.co")
    monkeypatch.setenv("SUPABASE_JWT_AUDIENCE", "authenticated")
    get_settings.cache_clear()

    mock_db = MagicMock()
    mock_db.execute.return_value.scalars.return_value.all.return_value = []
    mock_db.execute.return_value.scalars.return_value.first.return_value = None
    app.dependency_overrides[get_db] = lambda: mock_db

    yield
    app.dependency_overrides.clear()
    get_settings.cache_clear()
    get_jwt_verifier().clear_cache()


def _make_rs256_token(
    private_key: Any,
    *,
    sub: str = "11111111-1111-4111-8111-111111111111",
    iss: str = "https://example-project.supabase.co/auth/v1",
    aud: str = "authenticated",
    exp_delta_seconds: int = 3600,
    kid: str = "test-kid-1",
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "iss": iss,
        "aud": aud,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=exp_delta_seconds)).timestamp()),
        "role": "authenticated",
    }
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": kid})


def test_valid_supabase_jwt_permits_own_data(monkeypatch: pytest.MonkeyPatch):
    """1. Valid Supabase JWT permits access to the student's own data."""
    priv, jwk_dict = _generate_rsa_keypair()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [jwk_dict]}
    mock_resp.raise_for_status.return_value = None
    monkeypatch.setattr("app.core.security.httpx.get", lambda *a, **kw: mock_resp)

    student_id = "11111111-1111-4111-8111-111111111111"
    token = _make_rs256_token(priv, sub=student_id)
    client = TestClient(app)

    resp = client.get(
        f"/api/v1/students/{student_id}/diagnostics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["student_id"] == student_id


def test_missing_authorization_header_returns_401():
    """2. Missing Authorization header returns 401."""
    client = TestClient(app)
    resp = client.get("/api/v1/students/11111111-1111-4111-8111-111111111111/diagnostics")
    assert resp.status_code == 401


def test_invalid_jwt_signature_returns_401(monkeypatch: pytest.MonkeyPatch):
    """3. Invalid JWT signature returns 401."""
    priv_real, jwk_dict = _generate_rsa_keypair()
    priv_attacker, _ = _generate_rsa_keypair()

    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [jwk_dict]}
    mock_resp.raise_for_status.return_value = None
    monkeypatch.setattr("app.core.security.httpx.get", lambda *a, **kw: mock_resp)

    token = _make_rs256_token(priv_attacker)
    client = TestClient(app)
    resp = client.get(
        "/api/v1/students/11111111-1111-4111-8111-111111111111/diagnostics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 401


def test_expired_jwt_returns_401(monkeypatch: pytest.MonkeyPatch):
    """4. Expired JWT returns 401."""
    priv, jwk_dict = _generate_rsa_keypair()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [jwk_dict]}
    mock_resp.raise_for_status.return_value = None
    monkeypatch.setattr("app.core.security.httpx.get", lambda *a, **kw: mock_resp)

    token = _make_rs256_token(priv, exp_delta_seconds=-60)
    client = TestClient(app)
    resp = client.get(
        "/api/v1/students/11111111-1111-4111-8111-111111111111/diagnostics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 401


def test_incorrect_issuer_or_audience_returns_401(monkeypatch: pytest.MonkeyPatch):
    """5. Incorrect issuer or audience returns 401."""
    priv, jwk_dict = _generate_rsa_keypair()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [jwk_dict]}
    mock_resp.raise_for_status.return_value = None
    monkeypatch.setattr("app.core.security.httpx.get", lambda *a, **kw: mock_resp)

    client = TestClient(app)
    bad_iss = _make_rs256_token(priv, iss="https://evil.supabase.co/auth/v1")
    assert (
        client.get(
            "/api/v1/students/11111111-1111-4111-8111-111111111111/diagnostics",
            headers={"Authorization": f"Bearer {bad_iss}"},
        ).status_code
        == 401
    )

    bad_aud = _make_rs256_token(priv, aud="anon")
    assert (
        client.get(
            "/api/v1/students/11111111-1111-4111-8111-111111111111/diagnostics",
            headers={"Authorization": f"Bearer {bad_aud}"},
        ).status_code
        == 401
    )


def test_student_a_cannot_access_student_b_endpoints(monkeypatch: pytest.MonkeyPatch):
    """6. Student A cannot access Student B's endpoints (403)."""
    priv, jwk_dict = _generate_rsa_keypair()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [jwk_dict]}
    mock_resp.raise_for_status.return_value = None
    monkeypatch.setattr("app.core.security.httpx.get", lambda *a, **kw: mock_resp)

    student_a = "11111111-1111-4111-8111-111111111111"
    student_b = "22222222-2222-4222-8222-222222222222"
    token_a = _make_rs256_token(priv, sub=student_a)
    client = TestClient(app)

    resp = client.get(
        f"/api/v1/students/{student_b}/diagnostics",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert resp.status_code == 403


def test_x_student_id_alone_cannot_authenticate_production(monkeypatch: pytest.MonkeyPatch):
    """7. X-Student-Id alone cannot authenticate a production request."""
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    client = TestClient(app)

    resp = client.get(
        "/api/v1/students/11111111-1111-4111-8111-111111111111/diagnostics",
        headers={"X-Student-Id": "11111111-1111-4111-8111-111111111111"},
    )
    assert resp.status_code == 401


def test_admin_and_public_endpoints_preserved(monkeypatch: pytest.MonkeyPatch):
    """8 & 9. Admin authentication and public analytics endpoints remain functional."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    get_settings.cache_clear()
    client = TestClient(app)

    assert client.get("/api/v1/crawler/portals", headers={"X-Admin-Key": "test-admin-key"}).status_code == 200
    assert client.get("/api/v1/analytics/overview").status_code == 200


def test_jwks_caching_and_key_rotation(monkeypatch: pytest.MonkeyPatch):
    """10. JWKS verification caches keys and refreshes on unknown kid."""
    priv1, jwk1 = _generate_rsa_keypair()
    priv2, jwk2 = _generate_rsa_keypair()
    jwk2["kid"] = "test-kid-2"

    call_count = 0

    def fake_get(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"keys": [jwk1] if call_count == 1 else [jwk1, jwk2]}
        return resp

    monkeypatch.setattr("app.core.security.httpx.get", fake_get)
    client = TestClient(app)
    sid = "11111111-1111-4111-8111-111111111111"

    t1 = _make_rs256_token(priv1, sub=sid, kid="test-kid-1")
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {t1}"}).status_code == 200
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {t1}"}).status_code == 200
    assert call_count == 1  # Served from cache

    # New kid triggers rotation refresh
    t2 = _make_rs256_token(priv2, sub=sid, kid="test-kid-2")
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {t2}"}).status_code == 200
    assert call_count == 2


def test_hs256_valid_invalid_and_expired(monkeypatch: pytest.MonkeyPatch):
    """Verify HS256 valid token (200), wrong secret (401), and expired token (401)."""
    secret = "super-secret-hs256-key-for-testing"
    monkeypatch.setenv("SUPABASE_JWT_SECRET", secret)
    get_settings.cache_clear()

    sid = "11111111-1111-4111-8111-111111111111"
    now = datetime.now(timezone.utc)
    iss = "https://example-project.supabase.co/auth/v1"

    valid_tok = jwt.encode(
        {"sub": sid, "iss": iss, "aud": "authenticated", "exp": int((now + timedelta(minutes=10)).timestamp())},
        secret,
        algorithm="HS256",
    )
    wrong_tok = jwt.encode(
        {"sub": sid, "iss": iss, "aud": "authenticated", "exp": int((now + timedelta(minutes=10)).timestamp())},
        "wrong-secret",
        algorithm="HS256",
    )
    expired_tok = jwt.encode(
        {"sub": sid, "iss": iss, "aud": "authenticated", "exp": int((now - timedelta(minutes=5)).timestamp())},
        secret,
        algorithm="HS256",
    )

    client = TestClient(app)
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {valid_tok}"}).status_code == 200
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {wrong_tok}"}).status_code == 401
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401


def test_es256_valid_token_via_jwks(monkeypatch: pytest.MonkeyPatch):
    """Verify ES256 token verification via JWKS."""
    from cryptography.hazmat.primitives.asymmetric import ec

    priv = ec.generate_private_key(ec.SECP256R1())
    jwk_dict = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(priv.public_key()))
    jwk_dict["kid"] = "es256-kid-1"
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "ES256"

    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [jwk_dict]}
    mock_resp.raise_for_status.return_value = None
    monkeypatch.setattr("app.core.security.httpx.get", lambda *a, **kw: mock_resp)

    sid = "11111111-1111-4111-8111-111111111111"
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": sid,
            "iss": "https://example-project.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        priv,
        algorithm="ES256",
        headers={"kid": "es256-kid-1"},
    )
    client = TestClient(app)
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_jwks_timeout_and_http_500_fail_closed(monkeypatch: pytest.MonkeyPatch):
    """JWKS timeout or HTTP 500 must fail closed with 401."""
    import httpx

    priv, _ = _generate_rsa_keypair()
    token = _make_rs256_token(priv)
    client = TestClient(app)
    sid = "11111111-1111-4111-8111-111111111111"

    def raise_timeout(*a, **kw):
        raise httpx.TimeoutException("JWKS timeout")

    monkeypatch.setattr("app.core.security.httpx.get", raise_timeout)
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {token}"}).status_code == 401

    get_jwt_verifier().clear_cache()

    def raise_500(*a, **kw):
        req = httpx.Request("GET", "https://example-project.supabase.co/auth/v1/.well-known/jwks.json")
        resp = httpx.Response(500, request=req)
        raise httpx.HTTPStatusError("Server error", request=req, response=resp)

    monkeypatch.setattr("app.core.security.httpx.get", raise_500)
    assert client.get(f"/api/v1/students/{sid}/diagnostics", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_cross_student_telemetry_post_returns_403(monkeypatch: pytest.MonkeyPatch):
    """Student A cannot POST telemetry to Student B's endpoint."""
    priv, jwk_dict = _generate_rsa_keypair()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [jwk_dict]}
    mock_resp.raise_for_status.return_value = None
    monkeypatch.setattr("app.core.security.httpx.get", lambda *a, **kw: mock_resp)

    student_a = "11111111-1111-4111-8111-111111111111"
    student_b = "22222222-2222-4222-8222-222222222222"
    token_a = _make_rs256_token(priv, sub=student_a)
    client = TestClient(app)

    resp = client.post(
        f"/api/v1/students/{student_b}/telemetry",
        json={
            "test_id": "33333333-3333-4333-8333-333333333333",
            "student_id": student_b,
            "subject": "Physics",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "questions": [],
        },
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert resp.status_code == 403


def test_mock_test_submission_auth_ownership_and_idempotency(monkeypatch: pytest.MonkeyPatch):
    """Verify unauthenticated (401), cross-student (403), ownership (403), and valid idempotent (200) mock submission."""
    import uuid
    from app.api.v1.mock_tests import _service
    from app.schemas.mock_test import MockTestOptionPublic
    from app.services.mock_test_service import MockTestSessionState, StoredTestQuestion, ValidatedAnswerSpec

    priv, jwk_dict = _generate_rsa_keypair()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [jwk_dict]}
    mock_resp.raise_for_status.return_value = None
    monkeypatch.setattr("app.core.security.httpx.get", lambda *a, **kw: mock_resp)

    tid = uuid.uuid4()
    qid = uuid.uuid4()
    _service.store.save(
        MockTestSessionState(
            test_id=tid,
            subject="Physics",
            chapter="Optics",
            requested_question_count=1,
            duration_seconds=600,
            started_at=datetime.now(timezone.utc),
            notice=None,
            questions=(
                StoredTestQuestion(
                    question_id=qid,
                    question_number=1,
                    question_type="mcq_single",
                    subject="Physics",
                    chapter="Optics",
                    stem_markdown="Test stem",
                    has_latex=False,
                    format_data={},
                    shared_context=None,
                    positive_marks=4.0,
                    negative_marks=1.0,
                    options=(MockTestOptionPublic(option_label="A", option_text="1"),),
                    answer_spec=ValidatedAnswerSpec(kind="mcq", correct_labels=("A",), display_answer="A"),
                    explanation_markdown=None,
                    explanation_provenance=None,
                ),
            ),
        )
    )

    student_a = "11111111-1111-4111-8111-111111111111"
    student_b = "22222222-2222-4222-8222-222222222222"
    token_a = _make_rs256_token(priv, sub=student_a)
    token_b = _make_rs256_token(priv, sub=student_b)
    client = TestClient(app)

    # 1. Unauthenticated -> 401
    assert client.post(f"/api/v1/mock-tests/{tid}/submit", json={"responses": []}).status_code == 401

    # 2. Cross-student payload.student_id -> 403
    assert (
        client.post(
            f"/api/v1/mock-tests/{tid}/submit",
            json={"responses": [], "student_id": student_b},
            headers={"Authorization": f"Bearer {token_a}"},
        ).status_code
        == 403
    )

    # 3. Valid authenticated submission -> 200 with grading preserved
    res_ok = client.post(
        f"/api/v1/mock-tests/{tid}/submit",
        json={"responses": [{"question_id": str(qid), "selected_options": ["A"]}]},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["score"] == 4.0
    assert res_ok.json()["already_submitted"] is False

    # 4. Idempotent repeat by owner -> 200 already_submitted=True
    res_repeat = client.post(
        f"/api/v1/mock-tests/{tid}/submit",
        json={"responses": []},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert res_repeat.status_code == 200
    assert res_repeat.json()["already_submitted"] is True

    # 5. Another student cannot access/overwrite owner's session -> 403
    assert (
        client.post(
            f"/api/v1/mock-tests/{tid}/submit",
            json={"responses": []},
            headers={"Authorization": f"Bearer {token_b}"},
        ).status_code
        == 403
    )
