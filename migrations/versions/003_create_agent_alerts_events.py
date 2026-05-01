"""Create agent_alerts and agent_alert_events tables with RLS.
agent_alert_events is append-only (DB trigger blocks UPDATE/DELETE).

Revision ID: 003
Revises: 002
Create Date: 2026-05-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RLS_POLICY = "USING (tenant_id = current_setting('app.tenant_id', TRUE)::uuid)"


def _enable_rls(table: str, grants: str = "SELECT, INSERT, UPDATE, DELETE") -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"CREATE POLICY tenant_isolation ON {table} {_RLS_POLICY};")
    op.execute(f"GRANT {grants} ON {table} TO taa_app;")


def upgrade() -> None:
    op.create_table(
        "agent_alerts",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"),
                  nullable=False, primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("placement_id", sa.UUID(), nullable=False),
        sa.Column("alert_type", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), server_default="medium", nullable=False),
        sa.Column("state", sa.Text(), server_default="detected", nullable=False),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column("pay_period_start", sa.Date(), nullable=True),
        sa.Column("pay_period_end", sa.Date(), nullable=False),
        sa.Column("trigger_context", sa.JSON(), nullable=False),
        sa.Column("langgraph_thread_id", sa.Text(), nullable=True),
        sa.Column("detected_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("outreach_sent_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("first_reminder_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("escalated_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "placement_id", "pay_period_end", "alert_type",
            name="uq_agent_alerts_idempotency",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["placement_id"], ["placements.id"], ondelete="CASCADE"),
    )
    op.create_index("idx_agent_alerts_tenant_state", "agent_alerts", ["tenant_id", "state"])
    op.create_index(
        "idx_agent_alerts_tenant_placement_period",
        "agent_alerts",
        ["tenant_id", "placement_id", "pay_period_start"],
    )
    op.execute("""
        CREATE TRIGGER set_agent_alerts_updated_at
            BEFORE UPDATE ON agent_alerts
            FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)
    _enable_rls("agent_alerts")

    # agent_alert_events is append-only — no UPDATE or DELETE ever
    op.create_table(
        "agent_alert_events",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"),
                  nullable=False, primary_key=True),
        sa.Column("alert_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("actor_type", sa.Text(), server_default="agent", nullable=False),
        sa.Column("actor_id", sa.Text(), server_default="time_anomaly", nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column("reversal_available", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("prior_state_snapshot", sa.JSON(), nullable=True),
        sa.Column("reverses_event_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        # NO updated_at — this table is append-only
        sa.ForeignKeyConstraint(["alert_id"], ["agent_alerts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["reverses_event_id"], ["agent_alert_events.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        "idx_agent_alert_events_alert_created",
        "agent_alert_events",
        ["alert_id", "created_at"],
    )
    op.create_index(
        "idx_agent_alert_events_tenant_alert",
        "agent_alert_events",
        ["tenant_id", "alert_id"],
    )

    # DB-level append-only enforcement
    op.execute("""
        CREATE OR REPLACE FUNCTION raise_on_agent_alert_events_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'agent_alert_events is append-only';
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER enforce_agent_alert_events_append_only
            BEFORE UPDATE OR DELETE ON agent_alert_events
            FOR EACH ROW EXECUTE FUNCTION raise_on_agent_alert_events_mutation();
    """)

    # app role: SELECT + INSERT only (no UPDATE/DELETE — matches append-only rule)
    _enable_rls("agent_alert_events", grants="SELECT, INSERT")


def downgrade() -> None:
    op.execute("REVOKE SELECT, INSERT ON agent_alert_events FROM taa_app;")
    op.execute(
        "DROP TRIGGER IF EXISTS enforce_agent_alert_events_append_only ON agent_alert_events;"
    )
    op.execute("DROP FUNCTION IF EXISTS raise_on_agent_alert_events_mutation();")
    op.drop_index("idx_agent_alert_events_tenant_alert", table_name="agent_alert_events")
    op.drop_index("idx_agent_alert_events_alert_created", table_name="agent_alert_events")
    op.drop_table("agent_alert_events")

    op.execute("REVOKE SELECT, INSERT, UPDATE, DELETE ON agent_alerts FROM taa_app;")
    op.execute("DROP TRIGGER IF EXISTS set_agent_alerts_updated_at ON agent_alerts;")
    op.drop_index("idx_agent_alerts_tenant_placement_period", table_name="agent_alerts")
    op.drop_index("idx_agent_alerts_tenant_state", table_name="agent_alerts")
    op.drop_table("agent_alerts")
