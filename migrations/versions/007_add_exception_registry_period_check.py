"""Add period_end_date + scope/periodicity CHECK to exception_registry.

The detector suppression query distinguishes:
  - PERMANENT exceptions — apply to every period (period_end_date IS NULL)
  - CYCLE exceptions     — apply to one specific pay period (period_end_date NOT NULL)

A CHECK constraint enforces this invariant at the DB level so a malformed
exception row cannot enter the table from any path.

Revision ID: 007
Revises: 006
Create Date: 2026-05-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_CHECK_NAME = "chk_exception_registry_scope_periodicity"
_CHECK_SQL = (
    "(scope = 'PERMANENT' AND period_end_date IS NULL)"
    " OR (scope = 'CYCLE' AND period_end_date IS NOT NULL)"
)


def upgrade() -> None:
    op.add_column(
        "exception_registry",
        sa.Column("period_end_date", sa.Date(), nullable=True),
    )
    op.create_check_constraint(
        _CHECK_NAME,
        "exception_registry",
        _CHECK_SQL,
    )


def downgrade() -> None:
    op.drop_constraint(_CHECK_NAME, "exception_registry", type_="check")
    op.drop_column("exception_registry", "period_end_date")
