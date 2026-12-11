"""Add embedding status tracking columns to documents

Revision ID: 0002_add_embedding_status
Revises: 0001_initial_schema
Create Date: 2026-12-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_add_embedding_status"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("embedding_status", sa.String(50), nullable=False, server_default="pending"),
    )
    op.add_column(
        "documents",
        sa.Column("embedded_chunk_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "documents",
        sa.Column("embedding_error", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("documents", "embedding_error")
    op.drop_column("documents", "embedded_chunk_count")
    op.drop_column("documents", "embedding_status")
