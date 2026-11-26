"""Initial permanent storage (archive_storage) and processed exam data (exam_data) schemas.

Revision ID: 0001_initial_schemas
Revises:
Create Date: 2026-11-25 12:12:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.db.base import Base
import app.models  # noqa: F401
from app.models import EXAM_DATA_SCHEMA, STORAGE_SCHEMA

revision: str = "0001_initial_schemas"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {STORAGE_SCHEMA}"))
    bind.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {EXAM_DATA_SCHEMA}"))
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
