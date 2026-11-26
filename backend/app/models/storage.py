"""SQLAlchemy ORM models for the permanent storage registry schema.

Note: In Supabase PostgreSQL, the `storage` schema is reserved and owned by
`supabase_storage_admin` (raising InsufficientPrivilege on CREATE TABLE).
These models default to `archive_storage` (matching alembic/env.py) while
preserving the exact table and column definitions from storage-schema.sql.
"""

from datetime import datetime
import uuid

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

STORAGE_SCHEMA = "archive_storage"


class StorageSource(Base):
    """ORM model for sources registry table."""

    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint("length(trim(source_name)) > 0", name="chk_sources_name_nonempty"),
        {"schema": STORAGE_SCHEMA},
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source_name: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="pdf")
    original_filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_domain: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_attribution: Mapped[str | None] = mapped_column(Text, nullable=True)
    exam_category: Mapped[str | None] = mapped_column(Text, nullable=True)
    exam_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    exam_year: Mapped[int | None] = mapped_column(nullable=True)
    subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    paper_or_shift: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class StoredFile(Base):
    """ORM model for stored_files registry table."""

    __tablename__ = "stored_files"
    __table_args__ = (
        CheckConstraint("file_size_bytes >= 0", name="chk_stored_files_size_nonneg"),
        {"schema": STORAGE_SCHEMA},
    )

    file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    primary_source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{STORAGE_SCHEMA}.sources.source_id", ondelete="RESTRICT"),
        nullable=False,
    )
    s3_bucket: Mapped[str] = mapped_column(Text, nullable=False)
    s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    s3_version_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    storage_layer: Mapped[str] = mapped_column(String(32), nullable=False, default="raw")
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False, default="application/pdf")
    file_extension: Mapped[str] = mapped_column(Text, nullable=False, default="pdf")
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    pipeline_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
