"""Add unique constraint uq_question_math_assets_qid_order.

Revision ID: 0004_uq_math_assets_qid_order
Revises: 0003_add_doc_intelligence_tables
Create Date: 2026-12-18 11:38:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "0004_uq_math_assets_qid_order"
down_revision = "0003_add_doc_intelligence_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_question_math_assets_qid_order",
        "question_math_assets",
        ["question_id", "equation_order"],
        schema="exam_data",
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_question_math_assets_qid_order",
        "question_math_assets",
        schema="exam_data",
        type_="unique",
    )
