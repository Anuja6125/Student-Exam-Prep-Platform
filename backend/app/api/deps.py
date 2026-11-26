"""FastAPI dependency injection providers."""

from app.db.session import get_db
from app.storage.s3 import get_s3_client

__all__ = ["get_db", "get_s3_client"]
