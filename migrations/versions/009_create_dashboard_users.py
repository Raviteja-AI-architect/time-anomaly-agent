"""Create dashboard_users table.

Stores HITL dashboard user accounts per tenant. Each user has a hashed
password and a role (viewer | manager | admin). RLS is enforced so that
taa_app cannot read credentials across tenant boundaries.

Login queries run via the admin role (bypasses RLS). All other queries
use taa_app and are RLS-scoped.

Revision ID: 009
Revises: 008
Create Date: 2026-05-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "dashboard_users",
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
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("hashed_password", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), server_default="viewer", nullable=False),
        sa.Column("full_name", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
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
    op.create_unique_constraint(
        "uq_dashboard_users_tenant_email", "dashboard_users", ["tenant_id", "email"]
    )
    op.create_index(
        "idx_dashboard_users_tenant_email",
        "dashboard_users",
        ["tenant_id", "email"],
    )
    op.execute("ALTER TABLE dashboard_users ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE dashboard_users FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation_policy ON dashboard_users
        USING (tenant_id = current_setting('app.tenant_id', TRUE)::uuid)
        """
    )
    op.execute(
        """
        CREATE TRIGGER set_dashboard_users_updated_at
        BEFORE UPDATE ON dashboard_users
        FOR EACH ROW EXECUTE FUNCTION update_updated_at_column()
        """
    )
    # taa_app: SELECT for JWT validation, INSERT/UPDATE for user management.
    # No DELETE — deactivate via is_active=false instead.
    op.execute("GRANT SELECT, INSERT, UPDATE ON dashboard_users TO taa_app")


def downgrade() -> None:
    op.execute("REVOKE SELECT, INSERT, UPDATE ON dashboard_users FROM taa_app")
    op.execute(
        "DROP TRIGGER IF EXISTS set_dashboard_users_updated_at ON dashboard_users"
    )
    op.execute("DROP POLICY IF EXISTS tenant_isolation_policy ON dashboard_users")
    op.drop_index("idx_dashboard_users_tenant_email", table_name="dashboard_users")
    op.drop_constraint(
        "uq_dashboard_users_tenant_email", "dashboard_users", type_="unique"
    )
    op.drop_table("dashboard_users")
