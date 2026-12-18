"""Add exam_data.question_math_assets and exam_data.document_processing_runs.

Revision ID: 0003_add_doc_intelligence_tables
Revises: 0002_add_question_assets
Create Date: 2026-12-18 11:35:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_add_doc_intelligence_tables"
down_revision = "0002_add_question_assets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "question_math_assets",
        sa.Column("math_asset_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "question_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exam_data.questions.question_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "raw_file_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("archive_storage.stored_files.file_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "stored_file_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("archive_storage.stored_files.file_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("equation_order", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("source_page_number", sa.Integer(), nullable=False),
        sa.Column("bbox", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("latex", sa.Text(), nullable=True),
        sa.Column("extraction_method", sa.String(length=32), nullable=False),
        sa.Column("latex_verification_status", sa.String(length=32), nullable=False, server_default="needs_review"),
        sa.Column("verification_status", sa.String(length=32), nullable=False, server_default="needs_review"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("equation_order > 0", name="chk_math_assets_order_pos"),
        sa.CheckConstraint("source_page_number > 0", name="chk_math_assets_page_pos"),
        sa.CheckConstraint(
            "extraction_method IN ('pymupdf_crop', 'vision_crop', 'ocr_math')",
            name="chk_math_assets_method",
        ),
        sa.CheckConstraint(
            "latex_verification_status IN ('needs_review', 'verified', 'rejected')",
            name="chk_math_assets_latex_status",
        ),
        sa.CheckConstraint(
            "verification_status IN ('needs_review', 'verified', 'rejected')",
            name="chk_math_assets_status",
        ),
        schema="exam_data",
    )
    op.create_index("ix_question_math_assets_qid_order", "question_math_assets", ["question_id", "equation_order"], schema="exam_data")
    op.create_index("ix_question_math_assets_status", "question_math_assets", ["verification_status"], schema="exam_data")

    op.create_table(
        "document_processing_runs",
        sa.Column("run_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "raw_file_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("archive_storage.stored_files.file_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("last_completed_page", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_pages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stage_status", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("error_log", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')", name="chk_doc_runs_status"),
        sa.CheckConstraint("last_completed_page >= 0", name="chk_doc_runs_last_page"),
        schema="exam_data",
    )
    op.create_index("ix_doc_processing_runs_raw_file_id", "document_processing_runs", ["raw_file_id"], schema="exam_data")


def downgrade() -> None:
    op.drop_index("ix_doc_processing_runs_raw_file_id", table_name="document_processing_runs", schema="exam_data")
    op.drop_table("document_processing_runs", schema="exam_data")
    op.drop_index("ix_question_math_assets_status", table_name="question_math_assets", schema="exam_data")
    op.drop_index("ix_question_math_assets_qid_order", table_name="question_math_assets", schema="exam_data")
    op.drop_table("question_math_assets", schema="exam_data")
