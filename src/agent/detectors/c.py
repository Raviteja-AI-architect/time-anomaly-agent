"""C — Hours Over Limit & Variance detector.

Emits up to four AlertCandidates per call, one per subtype:
  C_REG      regular_hours > reg_hours_limit (40.0)      W2 only
  C_OT       ot_hours > ot_hours_limit (16.0)             W2 only
  C_TOTAL    total_hours > total_hours_limit (60.0)        any employment_type
  C_VARIANCE |actual - expected| / expected > tolerance   any employment_type

All thresholds are EXCLUSIVE — a value exactly at the limit does NOT trigger.

Spec reference: docs/brd/detector-spec.md — Group C.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text

import src.agent.detectors._helpers as _helpers
from src.agent.benchmarks import IBenchmarkProvider
from src.agent.detectors.types import AlertCandidate, DetectContext


async def _fetch_timesheet_row(
    ctx: DetectContext,
    placement_id: UUID,
) -> Any | None:
    """Fetch regular_hours, ot_hours, total_hours, status for the period."""
    stmt = text(
        "SELECT regular_hours, ot_hours, total_hours, status"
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
            "week_ending": ctx.as_of_date,
        },
    )
    return result.fetchone()


async def _fetch_placement_row(
    ctx: DetectContext,
    placement_id: UUID,
) -> Any | None:
    """Fetch employment_type for the placement."""
    stmt = text(
        "SELECT employment_type"
        " FROM placements"
        " WHERE tenant_id = :tenant_id"
        "   AND id = :placement_id"
        " LIMIT 1"
    )
    result = await ctx.session.execute(
        stmt,
        {
            "tenant_id": str(ctx.tenant_id),
            "placement_id": str(placement_id),
        },
    )
    return result.fetchone()


async def _check_subtype(
    ctx: DetectContext,
    placement_id: UUID,
    alert_type: str,
) -> bool:
    """Return True when the subtype should be skipped (suppressed or duplicate)."""
    if await _helpers.has_active_suppression(
        ctx.session,
        ctx.tenant_id,
        placement_id,
        ctx.as_of_date,
        alert_type,
    ):
        return True
    if await _helpers.has_open_alert_for_period(
        ctx.session,
        ctx.tenant_id,
        placement_id,
        ctx.as_of_date,
        alert_type,
    ):
        return True
    return False


async def detect_c(
    ctx: DetectContext,
    placement_id: UUID,
    benchmark: IBenchmarkProvider,
) -> list[AlertCandidate]:
    """Detect hours-over-limit and variance anomalies for one placement.

    Returns a list of AlertCandidates (0–4 items). Each subtype is evaluated
    independently; suppression of one does not affect the others.

    Suppression order per subtype:
      1. 'c' in ctx.config.disabled_detectors → return [] (all subtypes)
      2. has_active_suppression  (exception_registry PERMANENT or CYCLE)
      3. has_open_alert_for_period (duplicate guard)
    """
    # Gate: entire detector disabled.
    if "c" in ctx.config.disabled_detectors:
        return []

    period_end: date = ctx.as_of_date
    cfg = ctx.config
    candidates: list[AlertCandidate] = []

    # --- Query 1: timesheet for this period ---
    ts_row = await _fetch_timesheet_row(ctx, placement_id)
    if ts_row is None:
        return []

    # --- Query 2: placement employment_type ---
    pl_row = await _fetch_placement_row(ctx, placement_id)
    employment_type: str | None = pl_row.employment_type if pl_row is not None else None
    is_w2 = employment_type == "W2"

    # Helper: convert a Decimal (or anything numeric) to plain float for JSONB.
    def _f(val: Any) -> float:
        return float(val)

    # ------------------------------------------------------------------ C_REG
    if is_w2:
        reg_hours = ts_row.regular_hours
        if reg_hours is not None and Decimal(str(reg_hours)) > cfg.reg_hours_limit:
            if not await _check_subtype(ctx, placement_id, "C_REG"):
                candidates.append(
                    AlertCandidate(
                        tenant_id=ctx.tenant_id,
                        placement_id=placement_id,
                        alert_type="C_REG",
                        severity="HIGH",
                        period_end_date=period_end,
                        period_start_date=None,
                        trigger_context={
                            "alert_subtype": "C_REG",
                            "actual_hours": _f(reg_hours),
                            "limit": _f(cfg.reg_hours_limit),
                        },
                    )
                )

    # ------------------------------------------------------------------ C_OT
    if is_w2:
        ot_hours = ts_row.ot_hours
        if ot_hours is not None and Decimal(str(ot_hours)) > cfg.ot_hours_limit:
            if not await _check_subtype(ctx, placement_id, "C_OT"):
                candidates.append(
                    AlertCandidate(
                        tenant_id=ctx.tenant_id,
                        placement_id=placement_id,
                        alert_type="C_OT",
                        severity="HIGH",
                        period_end_date=period_end,
                        period_start_date=None,
                        trigger_context={
                            "alert_subtype": "C_OT",
                            "actual_hours": _f(ot_hours),
                            "limit": _f(cfg.ot_hours_limit),
                        },
                    )
                )

    # ----------------------------------------------------------------- C_TOTAL
    total_hours = ts_row.total_hours
    if total_hours is not None and Decimal(str(total_hours)) > cfg.total_hours_limit:
        if not await _check_subtype(ctx, placement_id, "C_TOTAL"):
            candidates.append(
                AlertCandidate(
                    tenant_id=ctx.tenant_id,
                    placement_id=placement_id,
                    alert_type="C_TOTAL",
                    severity="HIGH",
                    period_end_date=period_end,
                    period_start_date=None,
                    trigger_context={
                        "alert_subtype": "C_TOTAL",
                        "actual_hours": _f(total_hours),
                        "limit": _f(cfg.total_hours_limit),
                    },
                )
            )

    # --------------------------------------------------------------- C_VARIANCE
    expected: Decimal | None = await benchmark.get_expected(
        placement_id=placement_id,
        period_end_date=period_end,
        basis=cfg.variance_comparison_basis,
        lookback_periods=cfg.variance_lookback_periods,
    )
    if expected is not None and total_hours is not None:
        actual_dec = Decimal(str(total_hours))
        expected_dec = Decimal(str(expected))
        if expected_dec != Decimal("0"):
            deviation = abs(actual_dec - expected_dec) / expected_dec
            if deviation > cfg.variance_tolerance:
                if not await _check_subtype(ctx, placement_id, "C_VARIANCE"):
                    candidates.append(
                        AlertCandidate(
                            tenant_id=ctx.tenant_id,
                            placement_id=placement_id,
                            alert_type="C_VARIANCE",
                            severity="MEDIUM",
                            period_end_date=period_end,
                            period_start_date=None,
                            trigger_context={
                                "alert_subtype": "C_VARIANCE",
                                "actual_hours": _f(total_hours),
                                "expected_hours": _f(expected_dec),
                                "deviation_pct": _f(deviation),
                                "limit": _f(cfg.variance_tolerance),
                            },
                        )
                    )

    return candidates
