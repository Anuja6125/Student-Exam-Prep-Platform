"""Add exam_data.question_assets table for visual diagram assets.

Revision ID: 0002_add_question_assets
Revises: 0001_initial_schemas
Create Date: 2026-12-16 00:38:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_add_question_assets"
down_revision: Union[str, None] = "0001_initial_schemas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "question_assets",
        sa.Column("asset_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("question_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("stored_file_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("option_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("display_order", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("source_page_number", sa.Integer(), nullable=False),
        sa.Column("bbox", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("extraction_method", sa.String(length=32), nullable=False),
        sa.Column(
            "verification_status",
            sa.String(length=32),
            nullable=False,
            server_default="needs_review",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("asset_id"),
        sa.ForeignKeyConstraint(
            ["question_id"],
            ["exam_data.questions.question_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["stored_file_id"],
            ["archive_storage.stored_files.file_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["option_id"],
            ["exam_data.question_options.option_id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "role IN ('stem', 'option', 'explanation')",
            name="chk_question_assets_role",
        ),
        sa.CheckConstraint(
            "extraction_method IN ('embedded_raster', 'page_crop')",
            name="chk_question_assets_extraction_method",
        ),
        sa.CheckConstraint(
            "verification_status IN ('needs_review', 'verified', 'rejected')",
            name="chk_question_assets_verification_status",
        ),
        sa.CheckConstraint("display_order > 0", name="chk_question_assets_display_order_pos"),
        sa.CheckConstraint("source_page_number > 0", name="chk_question_assets_page_pos"),
        sa.CheckConstraint(
            "(role = 'option' AND option_id IS NOT NULL) OR (role <> 'option' AND option_id IS NULL)",
            name="chk_question_assets_option_role",
        ),
        sa.CheckConstraint(
            "bbox IS NULL OR ("
            "(bbox ? 'x0') AND (bbox ? 'y0') AND (bbox ? 'x1') AND (bbox ? 'y1') AND (bbox ? 'dpi') "
            "AND ((bbox->>'x1')::float > (bbox->>'x0')::float) "
            "AND ((bbox->>'y1')::float > (bbox->>'y0')::float) "
            "AND ((bbox->>'dpi')::float > 0)"
            ")",
            name="chk_question_assets_bbox_valid",
        ),
        schema="exam_data",
    )
    op.create_index(
        "ix_question_assets_question_id",
        "question_assets",
        ["question_id"],
        schema="exam_data",
    )
    op.create_index(
        "ix_question_assets_stored_file_id",
        "question_assets",
        ["stored_file_id"],
        schema="exam_data",
    )
    op.create_index(
        "ix_question_assets_verification_status",
        "question_assets",
        ["verification_status"],
        schema="exam_data",
    )
    op.create_index(
        "ix_question_assets_question_order",
        "question_assets",
        ["question_id", "display_order"],
        schema="exam_data",
    )


def downgrade() -> None:
    op.drop_index("ix_question_assets_question_order", table_name="question_assets", schema="exam_data")
    op.drop_index("ix_question_assets_verification_status", table_name="question_assets", schema="exam_data")
    op.drop_index("ix_question_assets_stored_file_id", table_name="question_assets", schema="exam_data")
    op.drop_index("ix_question_assets_question_id", table_name="question_assets", schema="exam_data")
    op.drop_table("question_assets", schema="exam_data")
