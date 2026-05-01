"""Benchmark providers for Group C variance detection.

A benchmark answers: "what should hours_total look like for this placement
and period?" The detector compares the actual to this expected value and
fires C_VARIANCE when |actual - expected| / expected exceeds tolerance.

Per BRD §Group C:
- basis ∈ {employee, placement, role, client}
- lookback window: variance_lookback_periods (default 8)
- < 3 historical periods for the chosen basis → return None (do not fire)
- the period being scored is excluded from the average
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Protocol, runtime_checkable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


_MIN_HISTORY_PERIODS = 3


@runtime_checkable
class IBenchmarkProvider(Protocol):
    """Anything that can answer "expected hours for this placement & period"."""

    async def get_expected(
        self,
        *,
        placement_id: UUID,
        period_end_date: date,
        basis: str,
        lookback_periods: int,
    ) -> Decimal | None: ...


class HistoricalAverageProvider:
    """Average of `total_hours` from `timesheets` over the lookback window.

    The session passed in is tenant-scoped — RLS prevents cross-tenant
    contamination of the averages.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_expected(
        self,
        *,
        placement_id: UUID,
        period_end_date: date,
        basis: str,
        lookback_periods: int,
    ) -> Decimal | None:
        if basis in ("employee", "placement"):
            sql = (
                "SELECT total_hours FROM timesheets"
                " WHERE placement_id = :placement_id"
                "   AND week_ending < :period_end"
                "   AND total_hours IS NOT NULL"
                " ORDER BY week_ending DESC"
                " LIMIT :lookback"
            )
            params = {
                "placement_id": str(placement_id),
                "period_end": period_end_date,
                "lookback": lookback_periods,
            }
        elif basis == "role":
            sql = (
                "SELECT t.total_hours FROM timesheets t"
                " JOIN placements p ON p.id = t.placement_id"
                " WHERE p.job_title = ("
                "       SELECT job_title FROM placements WHERE id = :placement_id"
                "   )"
                "   AND t.week_ending < :period_end"
                "   AND t.total_hours IS NOT NULL"
                " ORDER BY t.week_ending DESC"
                " LIMIT :lookback"
            )
            params = {
                "placement_id": str(placement_id),
                "period_end": period_end_date,
                "lookback": lookback_periods,
            }
        elif basis == "client":
            sql = (
                "SELECT t.total_hours FROM timesheets t"
                " JOIN placements p ON p.id = t.placement_id"
                " WHERE p.client_name = ("
                "       SELECT client_name FROM placements WHERE id = :placement_id"
                "   )"
                "   AND t.week_ending < :period_end"
                "   AND t.total_hours IS NOT NULL"
                " ORDER BY t.week_ending DESC"
                " LIMIT :lookback"
            )
            params = {
                "placement_id": str(placement_id),
                "period_end": period_end_date,
                "lookback": lookback_periods,
            }
        else:
            msg = f"unknown variance basis: {basis!r}"
            raise ValueError(msg)

        result = await self._session.execute(text(sql), params)
        rows = [row[0] for row in result.fetchall() if row[0] is not None]
        if len(rows) < _MIN_HISTORY_PERIODS:
            return None
        total = sum(rows, Decimal("0"))
        avg = total / Decimal(len(rows))
        return avg.quantize(Decimal("0.01"))
