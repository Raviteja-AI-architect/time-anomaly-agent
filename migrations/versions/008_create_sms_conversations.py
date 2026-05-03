"""Create sms_conversations table.

Stores per-tenant SMS conversation threads linked to agent_alerts.
RLS is enabled and forced; the tenant_isolation_policy mirrors every other
tenant-scoped table in this project.

Revision ID: 008
Revises: 007
Create Date: 2026-05-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "sms_conversations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
            primary_key=True,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "alert_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_alerts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("phone_number", sa.Text(), nullable=False),
        sa.Column("conversation_state", sa.Text(), nullable=False),
        sa.Column(
            "turns",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("last_inbound_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_outbound_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "idx_sms_conversations_tenant_phone_state",
        "sms_conversations",
        ["tenant_id", "phone_number", "conversation_state"],
    )
    op.create_unique_constraint(
        "uq_sms_conversations_alert", "sms_conversations", ["alert_id"]
    )
    op.execute("ALTER TABLE sms_conversations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sms_conversations FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation_policy ON sms_conversations
        USING (tenant_id = current_setting('app.tenant_id', TRUE)::uuid)
        """
    )
    op.execute(
        """
        CREATE TRIGGER set_sms_conversations_updated_at
        BEFORE UPDATE ON sms_conversations
        FOR EACH ROW EXECUTE FUNCTION update_updated_at_column()
        """
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON sms_conversations TO taa_app")


def downgrade() -> None:
    op.execute("REVOKE SELECT, INSERT, UPDATE ON sms_conversations FROM taa_app")
    op.execute(
        "DROP TRIGGER IF EXISTS set_sms_conversations_updated_at ON sms_conversations"
    )
    op.execute("DROP POLICY IF EXISTS tenant_isolation_policy ON sms_conversations")
    op.drop_constraint("uq_sms_conversations_alert", "sms_conversations", type_="unique")
    op.drop_index(
        "idx_sms_conversations_tenant_phone_state", table_name="sms_conversations"
    )
    op.drop_table("sms_conversations")
