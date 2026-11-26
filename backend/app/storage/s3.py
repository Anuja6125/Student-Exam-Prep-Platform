"""Reusable AWS S3 client wrapper isolated from API routes."""

from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config

from app.core.config import get_settings


class S3StorageClient:
    """Thin, testable Boto3 S3 wrapper configured via environment variables."""

    def __init__(
        self,
        bucket_name: str,
        region_name: str,
        aws_access_key_id: str | None = None,
        aws_secret_access_key: str | None = None,
    ) -> None:
        self.bucket_name = bucket_name
        self.region_name = region_name
        self._client: Any = boto3.client(
            "s3",
            region_name=region_name,
            aws_access_key_id=aws_access_key_id,
            aws_secret_access_key=aws_secret_access_key,
            config=Config(
                signature_version="s3v4",
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    @property
    def client(self) -> Any:
        """Expose underlying boto3 S3 client for service-layer operations."""
        return self._client


@lru_cache
def get_s3_client() -> S3StorageClient:
    """Create and cache an S3StorageClient from application settings."""
    settings = get_settings()
    if not settings.s3_bucket_name:
        raise RuntimeError("S3_BUCKET_NAME is not configured in environment.")

    return S3StorageClient(
        bucket_name=settings.s3_bucket_name,
        region_name=settings.aws_region,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
    )
