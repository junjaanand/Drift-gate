"""Initial DriftGate schema v1 (core tables, partial indexes, consumer_demo schema).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS vendor_sim")
    op.execute("CREATE SCHEMA IF NOT EXISTS consumer_demo")

    op.create_table(
        "workspaces",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("demo", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("autonomy_level", sa.String(8), nullable=False, server_default="L1"),
        sa.Column("heal_cases_per_hour", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("llm_budget_micros", sa.BigInteger(), nullable=False, server_default="500000"),
        sa.Column("llm_spent_micros", sa.BigInteger(), nullable=False, server_default="0"),
    )

    op.create_table(
        "sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("signing_secret_enc", sa.Text(), nullable=False),
        sa.Column("downstream_signing_secret_enc", sa.Text(), nullable=False),
        sa.Column("docs_url", sa.Text(), nullable=True),
        sa.Column("destination_url", sa.Text(), nullable=False),
        sa.Column("ordering_mode", sa.String(16), nullable=False, server_default="per_key"),
        sa.Column("ordering_key_paths", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column(
            "unknown_key_policy", sa.String(24), nullable=False, server_default="hold_stream"
        ),
        sa.Column("rate_limit_rps", sa.Integer(), nullable=False, server_default="50"),
        sa.UniqueConstraint("workspace_id", "name", name="uq_sources_workspace_name"),
    )

    op.create_table(
        "canonical_types",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("json_schema", postgresql.JSONB(), nullable=False),
        sa.Column("invariants", postgresql.JSONB(), nullable=False, server_default="[]"),
    )

    op.create_table(
        "adapters",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column(
            "canonical_type_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("canonical_types.id"),
            nullable=False,
        ),
        sa.Column("active_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.UniqueConstraint("source_id", "event_type", name="uq_adapter_source_event"),
    )

    op.create_table(
        "adapter_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "adapter_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("adapters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("mapping", postgresql.JSONB(), nullable=False),
        sa.Column("mapping_hash", sa.String(64), nullable=False),
        sa.Column("input_contract", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="candidate"),
        sa.Column("origin", sa.String(24), nullable=False, server_default="human"),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("risk_tier", sa.String(8), nullable=False, server_default="R1"),
        sa.Column("verification", postgresql.JSONB(), nullable=True),
        sa.Column("rendered_code", sa.Text(), nullable=True),
        sa.Column("rendered_tests", sa.Text(), nullable=True),
        sa.Column("pr_url", sa.Text(), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "adapter_one_active",
        "adapter_versions",
        ["adapter_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "heal_cases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("state", sa.String(32), nullable=False, server_default="OPENED"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("debounce_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("iteration", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("resolver_path", sa.String(32), nullable=True),
        sa.Column("candidate_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("risk_tier", sa.String(8), nullable=True),
        sa.Column("escalation_reason", sa.Text(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("drained", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("drain_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("llm_spent_micros", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.create_index(
        "heal_one_open_per_stream",
        "heal_cases",
        ["workspace_id", "source_id", "event_type"],
        unique=True,
        postgresql_where=sa.text("state NOT IN ('resolved', 'closed')"),
    )

    op.create_table(
        "heal_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "heal_case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("heal_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("node", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("output", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
    )

    op.create_table(
        "events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(256), nullable=True),
        sa.Column("dedup_key", sa.String(128), nullable=False),
        sa.Column("event_type", sa.String(128), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("headers", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("raw_body", sa.LargeBinary(), nullable=False),
        sa.Column("body_sha256", sa.String(64), nullable=False),
        sa.Column("parsed", postgresql.JSONB(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="received"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("locked_by", sa.String(128), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ordering_key", sa.String(256), nullable=True),
        sa.Column(
            "ordering_key_provisional",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("adapter_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("canonical", postgresql.JSONB(), nullable=True),
        sa.Column("error", postgresql.JSONB(), nullable=True),
        sa.Column("heal_case_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("source_id", "dedup_key", name="events_dedup"),
    )
    op.create_index(
        "events_queue",
        "events",
        ["next_attempt_at", "received_at", "id"],
        postgresql_where=sa.text("status = 'received'"),
    )

    op.create_table(
        "event_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "event_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("kind", sa.String(48), nullable=False),
        sa.Column("detail", postgresql.JSONB(), nullable=False, server_default="{}"),
    )

    op.create_table(
        "edge_rejections",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("window_start", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "ledger",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(256), nullable=False),
        sa.Column("canonical", postgresql.JSONB(), nullable=False),
        sa.Column("healed_via_adapter_version", sa.String(64), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("workspace_id", "idempotency_key", name="uq_consumer_ledger_idem"),
        schema="consumer_demo",
    )


def downgrade() -> None:
    op.drop_table("ledger", schema="consumer_demo")
    op.drop_table("edge_rejections")
    op.drop_table("event_log")
    op.drop_index("events_queue", table_name="events")
    op.drop_table("events")
    op.drop_table("heal_steps")
    op.drop_index("heal_one_open_per_stream", table_name="heal_cases")
    op.drop_table("heal_cases")
    op.drop_index("adapter_one_active", table_name="adapter_versions")
    op.drop_table("adapter_versions")
    op.drop_table("adapters")
    op.drop_table("canonical_types")
    op.drop_table("sources")
    op.drop_table("workspaces")
    op.execute("DROP SCHEMA IF EXISTS consumer_demo CASCADE")
    op.execute("DROP SCHEMA IF EXISTS vendor_sim CASCADE")
