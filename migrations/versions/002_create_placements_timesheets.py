"""Create placements and timesheets tables with RLS.

Revision ID: 002
Revises: 001
Create Date: 2026-05-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RLS_POLICY = "USING (tenant_id = current_setting('app.tenant_id', TRUE)::uuid)"


def _enable_rls(table: str, grants: str = "SELECT, INSERT, UPDATE, DELETE") -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} {_RLS_POLICY};"
    )
    op.execute(f"GRANT {grants} ON {table} TO taa_app;")


def upgrade() -> None:
    op.create_table(
        "placements",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"),
                  nullable=False, primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("bullhorn_id", sa.Text(), nullable=False),
        sa.Column("candidate_name", sa.Text(), nullable=False),
        sa.Column("job_title", sa.Text(), nullable=True),
        sa.Column("client_name", sa.Text(), nullable=True),
        sa.Column("pay_rate", sa.Numeric(10, 4), nullable=True),
        sa.Column("bill_rate", sa.Numeric(10, 4), nullable=True),
        sa.Column("ot_rate", sa.Numeric(10, 4), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("timesheet_cycle_frequency", sa.Text(), nullable=True),
        sa.Column("timesheet_cycle_anchor_day", sa.SmallInteger(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("tenant_id", "bullhorn_id", name="uq_placements_tenant_bh_id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
    )
    op.create_index("idx_placements_tenant_bh_id", "placements", ["tenant_id", "bullhorn_id"])
    op.execute("""
        CREATE TRIGGER set_placements_updated_at
            BEFORE UPDATE ON placements
            FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)
    _enable_rls("placements")

    op.create_table(
        "timesheets",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"),
                  nullable=False, primary_key=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("bullhorn_id", sa.Text(), nullable=False),
        sa.Column("placement_id", sa.UUID(), nullable=False),
        sa.Column("week_ending", sa.Date(), nullable=False),
        sa.Column("regular_hours", sa.Numeric(8, 2), nullable=True),
        sa.Column("ot_hours", sa.Numeric(8, 2), nullable=True),
        sa.Column("total_hours", sa.Numeric(8, 2), nullable=True),
        sa.Column("bill_rate", sa.Numeric(10, 4), nullable=True),
        sa.Column("ot_rate", sa.Numeric(10, 4), nullable=True),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("status", sa.Text(), server_default="Submitted", nullable=False),
        sa.Column("raw_data", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("tenant_id", "bullhorn_id", name="uq_timesheets_tenant_bh_id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["placement_id"], ["placements.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "idx_timesheets_tenant_placement_week",
        "timesheets",
        ["tenant_id", "placement_id", "week_ending"],
    )
    op.execute("""
        CREATE TRIGGER set_timesheets_updated_at
            BEFORE UPDATE ON timesheets
            FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)
    _enable_rls("timesheets")


def downgrade() -> None:
    op.execute("REVOKE SELECT, INSERT, UPDATE, DELETE ON timesheets FROM taa_app;")
    op.execute("DROP TRIGGER IF EXISTS set_timesheets_updated_at ON timesheets;")
    op.drop_index("idx_timesheets_tenant_placement_week", table_name="timesheets")
    op.drop_table("timesheets")

    op.execute("REVOKE SELECT, INSERT, UPDATE, DELETE ON placements FROM taa_app;")
    op.execute("DROP TRIGGER IF EXISTS set_placements_updated_at ON placements;")
    op.drop_index("idx_placements_tenant_bh_id", table_name="placements")
    op.drop_table("placements")
