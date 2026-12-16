"""FastAPI dependency injection providers."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Header, HTTPException, status

from app.core.config import get_settings
from app.core.security import JWTVerificationError, get_jwt_verifier
from app.db.session import get_db
from app.storage.s3 import get_s3_client


def get_current_student_id(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> str:
    """Authenticate a student via `Authorization: Bearer <supabase_jwt>` and return `sub`."""
    if not authorization or not authorization.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Authorization header format. Expected 'Bearer <token>'.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = parts[1].strip()
    try:
        claims = get_jwt_verifier().verify_token(token)
    except JWTVerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return str(claims["sub"]).strip()


def require_admin_api_key(
    x_admin_key: Annotated[str | None, Header(alias="X-Admin-Key")] = None,
) -> None:
    """Enforce administrator authorization via the X-Admin-Key header.

    Fails closed (403) if ADMIN_API_KEY is not configured in the environment.
    Returns 401 if the header is missing, and 403 if the key is invalid.
    """
    settings = get_settings()
    expected = (settings.admin_api_key or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator endpoint is disabled: ADMIN_API_KEY is not configured.",
        )
    if not x_admin_key or not x_admin_key.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Admin-Key header.",
        )
    if not secrets.compare_digest(x_admin_key.strip(), expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid X-Admin-Key.",
        )


__all__ = ["get_current_student_id", "get_db", "get_s3_client", "require_admin_api_key"]
