"""Create bullhorn_credentials table with RLS (one encrypted row per tenant).

Revision ID: 005
Revises: 004
Create Date: 2026-05-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RLS_POLICY = "USING (tenant_id = current_setting('app.tenant_id', TRUE)::uuid)"


def upgrade() -> None:
    op.create_table(
        "bullhorn_credentials",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"),
                  nullable=False, primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False, unique=True),
        sa.Column("encrypted_access_token", sa.Text(), nullable=False),
        sa.Column("encrypted_refresh_token", sa.Text(), nullable=False),
        sa.Column("token_expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("rest_url", sa.Text(), nullable=False),
        sa.Column("auth_code", sa.Text(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
    )
    op.create_index("idx_bullhorn_credentials_tenant", "bullhorn_credentials", ["tenant_id"])
    op.execute("""
        CREATE TRIGGER set_bullhorn_credentials_updated_at
            BEFORE UPDATE ON bullhorn_credentials
            FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)

    op.execute("ALTER TABLE bullhorn_credentials ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE bullhorn_credentials FORCE ROW LEVEL SECURITY;")
    op.execute(f"CREATE POLICY tenant_isolation ON bullhorn_credentials {_RLS_POLICY};")
    op.execute("GRANT SELECT, INSERT, UPDATE ON bullhorn_credentials TO taa_app;")


def downgrade() -> None:
    op.execute("REVOKE SELECT, INSERT, UPDATE ON bullhorn_credentials FROM taa_app;")
    op.execute(
        "DROP TRIGGER IF EXISTS set_bullhorn_credentials_updated_at ON bullhorn_credentials;"
    )
    op.drop_index("idx_bullhorn_credentials_tenant", table_name="bullhorn_credentials")
    op.drop_table("bullhorn_credentials")
