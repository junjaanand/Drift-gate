"""Add llm_enabled toggle column to workspaces for Kill Switch.

Revision ID: 0003_workspace_llm_toggle
Revises: 0002_healing_tables
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_workspace_llm_toggle"
down_revision = "0002_healing_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspaces",
        sa.Column("llm_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )


def downgrade() -> None:
    op.drop_column("workspaces", "llm_enabled")
