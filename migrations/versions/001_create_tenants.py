"""Create tenants table, shared updated_at trigger, and taa_app app role.

Revision ID: 001
Revises:
Create Date: 2026-05-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Shared trigger function used by every table with updated_at
    op.execute("""
        CREATE OR REPLACE FUNCTION update_updated_at_column()
        RETURNS TRIGGER AS $$
        BEGIN
            NEW.updated_at = now();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)

    # Application role — non-superuser, RLS applies
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'taa_app') THEN
                CREATE ROLE taa_app WITH LOGIN PASSWORD 'taa_app'
                    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
            END IF;
        END
        $$;
    """)
    op.execute("GRANT CONNECT ON DATABASE time_anomaly TO taa_app;")
    op.execute("GRANT USAGE ON SCHEMA public TO taa_app;")

    # tenants is platform-wide — no RLS
    op.create_table(
        "tenants",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"),
                  nullable=False, primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False, unique=True),
        sa.Column("twilio_messaging_service_sid", sa.Text(), nullable=True),
        sa.Column("bullhorn_rest_url", sa.Text(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
    )

    op.execute("""
        CREATE TRIGGER set_tenants_updated_at
            BEFORE UPDATE ON tenants
            FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
    """)

    op.execute("GRANT SELECT, INSERT, UPDATE ON tenants TO taa_app;")


def downgrade() -> None:
    op.execute("REVOKE SELECT, INSERT, UPDATE ON tenants FROM taa_app;")
    op.execute("DROP TRIGGER IF EXISTS set_tenants_updated_at ON tenants;")
    op.drop_table("tenants")
    op.execute("DROP FUNCTION IF EXISTS update_updated_at_column();")
    # taa_app role is intentionally retained on downgrade — other migrations depend on it
