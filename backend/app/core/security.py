"""Supabase Auth JWT verification using JWKS (asymmetric) and optional HS256 fallback."""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx
import jwt
from jwt import InvalidTokenError, PyJWK

from app.core.config import Settings, get_settings

ASYMMETRIC_ALGORITHMS = ("RS256", "ES256")
SYMMETRIC_ALGORITHMS = ("HS256",)


class JWTVerificationError(Exception):
    """Raised when a Supabase access token cannot be cryptographically verified."""


class SupabaseJWTVerifier:
    """Verifies Supabase Auth JWTs via JWKS (RS256/ES256) or legacy HS256 secret."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jwks_cache: dict[str, PyJWK] = {}
        self._jwks_url_cached: str | None = None
        self._jwks_fetched_at: float = 0.0

    def clear_cache(self) -> None:
        """Clear cached JWKS keys (useful for tests and key rotation)."""
        with self._lock:
            self._jwks_cache.clear()
            self._jwks_url_cached = None
            self._jwks_fetched_at = 0.0

    @staticmethod
    def resolve_jwks_url(settings: Settings) -> str | None:
        if settings.supabase_jwks_url and settings.supabase_jwks_url.strip():
            return settings.supabase_jwks_url.strip()
        if settings.supabase_url and settings.supabase_url.strip():
            return f"{settings.supabase_url.strip().rstrip('/')}/auth/v1/.well-known/jwks.json"
        return None

    @staticmethod
    def resolve_issuer(settings: Settings) -> str | None:
        if settings.supabase_jwt_issuer and settings.supabase_jwt_issuer.strip():
            return settings.supabase_jwt_issuer.strip()
        if settings.supabase_url and settings.supabase_url.strip():
            return f"{settings.supabase_url.strip().rstrip('/')}/auth/v1"
        return None

    def _fetch_jwks(self, jwks_url: str, force_refresh: bool = False) -> dict[str, PyJWK]:
        settings = get_settings()
        ttl = max(60, int(settings.supabase_jwks_cache_ttl_seconds))
        now = time.monotonic()

        with self._lock:
            if (
                not force_refresh
                and self._jwks_url_cached == jwks_url
                and self._jwks_cache
                and (now - self._jwks_fetched_at) < ttl
            ):
                return self._jwks_cache

        try:
            resp = httpx.get(jwks_url, timeout=5.0)
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            raise JWTVerificationError("Unable to fetch Supabase JWKS keys.") from exc

        keys_list = payload.get("keys")
        if not isinstance(keys_list, list) or not keys_list:
            raise JWTVerificationError("Supabase JWKS response contains no signing keys.")

        parsed: dict[str, PyJWK] = {}
        for jwk_dict in keys_list:
            if isinstance(jwk_dict, dict) and jwk_dict.get("kid"):
                parsed[str(jwk_dict["kid"])] = PyJWK.from_dict(jwk_dict)

        if not parsed:
            raise JWTVerificationError("No valid key IDs found in Supabase JWKS.")

        with self._lock:
            self._jwks_cache = parsed
            self._jwks_url_cached = jwks_url
            self._jwks_fetched_at = time.monotonic()
            return self._jwks_cache

    def _get_signing_key(self, jwks_url: str, kid: str) -> PyJWK:
        keys = self._fetch_jwks(jwks_url, force_refresh=False)
        if kid in keys:
            return keys[kid]
        # Key rotation: force refresh once if kid is not in cache
        keys = self._fetch_jwks(jwks_url, force_refresh=True)
        if kid in keys:
            return keys[kid]
        raise JWTVerificationError("Signing key ID not found in Supabase JWKS.")

    def verify_token(self, token: str) -> dict[str, Any]:
        """Cryptographically verify a Supabase JWT and return its decoded claims."""
        settings = get_settings()
        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise JWTVerificationError("Malformed JWT header.") from exc

        alg = str(header.get("alg") or "").strip()
        issuer = self.resolve_issuer(settings)
        audience = (settings.supabase_jwt_audience or "").strip() or None
        is_prod = settings.app_env.strip().lower() == "production"

        if is_prod and (not issuer or not audience):
            raise JWTVerificationError(
                "Production JWT verification requires explicit issuer (SUPABASE_URL or SUPABASE_JWT_ISSUER) and audience (SUPABASE_JWT_AUDIENCE)."
            )

        decode_options = {
            "require": ["exp", "sub"],
            "verify_exp": True,
            "verify_iss": True if is_prod else bool(issuer),
            "verify_aud": True if is_prod else bool(audience),
        }

        if alg in ASYMMETRIC_ALGORITHMS:
            jwks_url = self.resolve_jwks_url(settings)
            if not jwks_url:
                raise JWTVerificationError(
                    "Supabase JWKS verification is not configured (set SUPABASE_URL or SUPABASE_JWKS_URL)."
                )
            kid = str(header.get("kid") or "").strip()
            if not kid:
                raise JWTVerificationError("Missing 'kid' in asymmetric JWT header.")
            signing_key = self._get_signing_key(jwks_url, kid)
            try:
                claims = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=[alg],
                    issuer=issuer,
                    audience=audience,
                    options=decode_options,
                )
            except InvalidTokenError as exc:
                raise JWTVerificationError(f"Invalid Supabase JWT: {exc}") from exc

        elif alg in SYMMETRIC_ALGORITHMS:
            secret = (settings.supabase_jwt_secret or "").strip()
            if not secret:
                raise JWTVerificationError(
                    "HS256 JWT received but SUPABASE_JWT_SECRET is not configured."
                )
            try:
                claims = jwt.decode(
                    token,
                    secret,
                    algorithms=[alg],
                    issuer=issuer,
                    audience=audience,
                    options=decode_options,
                )
            except InvalidTokenError as exc:
                raise JWTVerificationError(f"Invalid Supabase JWT: {exc}") from exc

        else:
            raise JWTVerificationError(f"Unsupported JWT signing algorithm: '{alg or 'none'}'.")

        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub.strip():
            raise JWTVerificationError("JWT is missing a valid 'sub' claim.")

        return claims


_verifier = SupabaseJWTVerifier()


def get_jwt_verifier() -> SupabaseJWTVerifier:
    """Return the singleton SupabaseJWTVerifier instance."""
    return _verifier
