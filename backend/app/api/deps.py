"""FastAPI dependency injection providers."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Header, HTTPException, status

from app.core.config import get_settings
from app.db.session import get_db
from app.storage.s3 import get_s3_client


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


__all__ = ["get_db", "get_s3_client", "require_admin_api_key"]
