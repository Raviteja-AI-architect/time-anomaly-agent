"""A1 — First-Miss detector.

Fires when a placement has no timesheet for the current period AND the previous
period is NOT also missing (which would put it in A2 territory instead).

Spec reference: docs/brd/detector-spec.md — Group A, Detector A1.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text

import src.agent.detectors._helpers as _helpers
from src.agent.detectors.types import AlertCandidate, DetectContext

# Statuses that, combined with zero/null hours, count as a missing timesheet.
_MISSING_STATUSES: frozenset[str] = frozenset({"New", "Draft"})


def _is_missing(row: Any | None) -> bool:
    """Return True if the timesheet row represents a missing/empty submission.

    A timesheet is considered missing when:
    - No row exists at all, OR
    - The status is in _MISSING_STATUSES AND total_hours is None or 0.
    """
    if row is None:
        return True
    if row.status in _MISSING_STATUSES:
        hours = row.total_hours
        return hours is None or Decimal(str(hours)) == Decimal("0")
    return False


async def _fetch_timesheet(
    ctx: DetectContext,
    placement_id: UUID,
    week_ending: date,
) -> Any | None:
    """Query a single timesheet row for the given placement + week_ending.

    Always includes tenant_id in the WHERE clause for defense-in-depth, even
    though RLS already constrains the session to the correct tenant.
    """
    stmt = text(
        "SELECT status, total_hours"
        " FROM timesheets"
        " WHERE tenant_id = :tenant_id"
        "   AND placement_id = :placement_id"
        "   AND week_ending = :week_ending"
        " LIMIT 1"
    )
    result = await ctx.session.execute(
        stmt,
        {
            "tenant_id": str(ctx.tenant_id),
            "placement_id": str(placement_id),
            "week_ending": week_ending,
        },
    )
    return result.fetchone()


async def detect_a1(
    ctx: DetectContext,
    placement_id: UUID,
) -> list[AlertCandidate]:
    """Detect a first-missing-timesheet anomaly for one placement.

    Returns a list containing at most one AlertCandidate with alert_type='A1'
    and severity='MEDIUM'.  Returns [] when no alert should be raised.

    Suppression order (first match short-circuits):
      1. 'a1' in ctx.config.disabled_detectors
      2. has_active_suppression (exception_registry PERMANENT or CYCLE)
      3. has_open_alert_for_period (duplicate guard)
    """
    # Step 1 — config gate: exact lowercase match only.
    if "a1" in ctx.config.disabled_detectors:
        return []

    period_end: date = ctx.as_of_date
    prev_period_end: date = period_end - timedelta(days=7)

    # Step 2 — is the current period missing?
    current_row = await _fetch_timesheet(ctx, placement_id, period_end)
    if not _is_missing(current_row):
        return []

    # Step 3 — is the previous period ALSO missing? If so, defer to A2.
    prev_row = await _fetch_timesheet(ctx, placement_id, prev_period_end)
    if _is_missing(prev_row):
        return []

    # Step 4 — exception-registry suppression.
    if await _helpers.has_active_suppression(
        ctx.session, ctx.tenant_id, placement_id, period_end, "A1"
    ):
        return []

    # Step 5 — duplicate open-alert guard.
    if await _helpers.has_open_alert_for_period(
        ctx.session, ctx.tenant_id, placement_id, period_end, "A1"
    ):
        return []

    # Step 6 — emit candidate.
    period_start: date = period_end - timedelta(days=6)

    return [
        AlertCandidate(
            tenant_id=ctx.tenant_id,
            placement_id=placement_id,
            alert_type="A1",
            severity="MEDIUM",
            period_end_date=period_end,
            period_start_date=period_start,
            trigger_context={
                "reason": "No timesheet submitted for the current pay period.",
                "period_end_date": period_end.isoformat(),
            },
        )
    ]
