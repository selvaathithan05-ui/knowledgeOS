"""Prepare schema for Supabase PostgreSQL (non-destructive)

Revision ID: 0004_supabase_postgres_readiness
Revises: 0003_add_users_and_ownership
Create Date: 2026-12-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_supabase_postgres_readiness"
down_revision: Union[str, None] = "0003_add_users_and_ownership"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "users",
        "hashed_password",
        existing_type=sa.String(255),
        nullable=True,
    )
    op.add_column(
        "documents",
        sa.Column("storage_bucket", sa.String(120), nullable=True),
    )
    op.add_column(
        "documents",
        sa.Column("storage_path", sa.String(500), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("documents", "storage_path")
    op.drop_column("documents", "storage_bucket")
    op.alter_column(
        "users",
        "hashed_password",
        existing_type=sa.String(255),
        nullable=False,
    )
