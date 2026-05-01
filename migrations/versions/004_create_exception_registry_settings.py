"""Create exception_registry and agent_settings tables with RLS.

Revision ID: 004
Revises: 003
Create Date: 2026-05-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "004"
down_revision: Union[str, None] = "003"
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
        "exception_registry",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"),
                  nullable=False, primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.Text(), server_default="time_anomaly", nullable=False),
        sa.Column("alert_type", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.Text(), server_default="placement", nullable=False),
        sa.Column("entity_id", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("trigger_context", sa.JSON(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("magnitude_threshold", sa.Numeric(10, 4), nullable=True),
        sa.Column("original_magnitude", sa.Numeric(10, 4), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "idx_exception_registry_lookup",
        "exception_registry",
        ["tenant_id", "agent_id", "alert_type", "entity_type", "entity_id"],
    )
    op.execute("""
        CREATE TRIGGER set_exception_registry_updated_at
            BEFORE UPDATE ON exception_registry
            FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)
    _enable_rls("exception_registry")

    op.create_table(
        "agent_settings",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"),
                  nullable=False, primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("agent_type", sa.Text(), server_default="time_anomaly", nullable=False),
        sa.Column("setting_key", sa.Text(), nullable=False),
        sa.Column("setting_value", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.Text(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "agent_type", "setting_key",
            name="uq_agent_settings_tenant_type_key",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
    )
    op.execute("""
        CREATE TRIGGER set_agent_settings_updated_at
            BEFORE UPDATE ON agent_settings
            FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)
    _enable_rls("agent_settings")


def downgrade() -> None:
    op.execute("REVOKE SELECT, INSERT, UPDATE, DELETE ON agent_settings FROM taa_app;")
    op.execute("DROP TRIGGER IF EXISTS set_agent_settings_updated_at ON agent_settings;")
    op.drop_table("agent_settings")

    op.execute("REVOKE SELECT, INSERT, UPDATE, DELETE ON exception_registry FROM taa_app;")
    op.execute("DROP TRIGGER IF EXISTS set_exception_registry_updated_at ON exception_registry;")
    op.drop_index("idx_exception_registry_lookup", table_name="exception_registry")
    op.drop_table("exception_registry")
