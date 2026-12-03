"""Add ok/error trace columns on llm_calls and persistent canary_stats on adapter_versions.

Revision ID: 0004_llm_status_and_canary
Revises: 0003_workspace_llm_toggle
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_llm_status_and_canary"
down_revision = "0003_workspace_llm_toggle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_calls",
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "llm_calls",
        sa.Column("error", sa.Text(), nullable=True),
    )
    op.add_column(
        "adapter_versions",
        sa.Column("canary_stats", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("adapter_versions", "canary_stats")
    op.drop_column("llm_calls", "error")
    op.drop_column("llm_calls", "ok")
