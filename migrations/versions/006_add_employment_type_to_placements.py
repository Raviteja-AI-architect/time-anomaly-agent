"""Add employment_type column + index to placements (Group C eligibility gate).

NULL means classification unknown; C_REG / C_OT skip with INFO log in that case.
Only rows with employment_type='W2' fire C_REG and C_OT alerts.

Revision ID: 006
Revises: 005
Create Date: 2026-05-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "placements",
        sa.Column("employment_type", sa.Text(), nullable=True),
    )
    op.create_index(
        "idx_placements_tenant_employment",
        "placements",
        ["tenant_id", "employment_type"],
    )


def downgrade() -> None:
    op.drop_index("idx_placements_tenant_employment", table_name="placements")
    op.drop_column("placements", "employment_type")
