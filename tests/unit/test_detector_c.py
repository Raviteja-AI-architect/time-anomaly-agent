"""Unit tests for the C (hours over limit + variance) detector.

Spec reference: docs/brd/detector-spec.md — Group C.

The C detector emits up to four alert subtypes from a single function call:
  - C_REG      : regular_hours > reg_hours_limit (40.0), W2 placements only
  - C_OT       : ot_hours > ot_hours_limit (16.0), W2 placements only
  - C_TOTAL    : total_hours > total_hours_limit (60.0), any employment_type
  - C_VARIANCE : abs(actual - expected) / expected > variance_tolerance (0.20), any type

All thresholds are EXCLUSIVE — a value exactly at the limit does NOT trigger.

Cross-cutting suppression (applied independently per subtype):
  1. 'c' in ctx.config.disabled_detectors → return [] (all four subtypes disabled)
  2. has_active_suppression per subtype
  3. has_open_alert_for_period per subtype

DB queries expected:
  - Query 1: timesheets row for (placement_id, week_ending=ctx.as_of_date)
             columns: regular_hours, ot_hours, total_hours, status
  - Query 2: placements row for placement_id
             columns: employment_type

All DB interactions are mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agent.detectors.types import AlertCandidate, DetectContext, TimeAnomalyConfig

# ---------------------------------------------------------------------------
# Module path constants for patching
# ---------------------------------------------------------------------------

_HELPERS_MODULE = "src.agent.detectors._helpers"
_HAS_OPEN_ALERT = f"{_HELPERS_MODULE}.has_open_alert_for_period"
_HAS_SUPPRESSION = f"{_HELPERS_MODULE}.has_active_suppression"

# Fixed period used across all tests.
_PERIOD_END = date(2025, 4, 27)

# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


def _make_ctx(
    *,
    disabled_detectors: frozenset[str] | None = None,
    reg_hours_limit: Decimal = Decimal("40.0"),
    ot_hours_limit: Decimal = Decimal("16.0"),
    total_hours_limit: Decimal = Decimal("60.0"),
    variance_tolerance: Decimal = Decimal("0.20"),
    as_of_date: date = _PERIOD_END,
) -> DetectContext:
    """Build a DetectContext with a mocked AsyncSession and configurable thresholds."""
    config = TimeAnomalyConfig(
        disabled_detectors=disabled_detectors if disabled_detectors is not None else frozenset(),
        reg_hours_limit=reg_hours_limit,
        ot_hours_limit=ot_hours_limit,
        total_hours_limit=total_hours_limit,
        variance_tolerance=variance_tolerance,
    )
    session = MagicMock()
    session.execute = AsyncMock()
    return DetectContext(
        tenant_id=uuid.uuid4(),
        as_of_date=as_of_date,
        config=config,
        session=session,
    )


def _placement_id() -> uuid.UUID:
    return uuid.uuid4()


def _make_timesheet_row(
    *,
    regular_hours: Decimal | None = Decimal("0"),
    ot_hours: Decimal | None = Decimal("0"),
    total_hours: Decimal | None = Decimal("0"),
    status: str = "Submitted",
) -> Any:
    """Return a mock object that looks like a SQLAlchemy Row for the timesheets table."""
    row = MagicMock()
    row.regular_hours = regular_hours
    row.ot_hours = ot_hours
    row.total_hours = total_hours
    row.status = status
    return row


def _make_placement_row(*, employment_type: str | None = "W2") -> Any:
    """Return a mock object that looks like a SQLAlchemy Row for the placements table."""
    row = MagicMock()
    row.employment_type = employment_type
    return row


def _session_returns(
    ctx: DetectContext,
    *,
    timesheet_row: Any | None,
    placement_row: Any | None,
) -> None:
    """Configure ctx.session.execute with a two-call side_effect.

    The detector is expected to issue:
      1st execute → timesheet row (regular_hours, ot_hours, total_hours, status)
      2nd execute → placement row (employment_type)

    Either result may be None to simulate a missing row.
    """
    ts_result = MagicMock()
    ts_result.fetchone.return_value = timesheet_row

    pl_result = MagicMock()
    pl_result.fetchone.return_value = placement_row

    ctx.session.execute.side_effect = [ts_result, pl_result]


def _make_benchmark(*, expected: Decimal | None = Decimal("50.0")) -> AsyncMock:
    """Return an IBenchmarkProvider mock whose get_expected returns `expected`."""
    benchmark = MagicMock()
    benchmark.get_expected = AsyncMock(return_value=expected)
    return benchmark


# ---------------------------------------------------------------------------
# Test 1 — C_REG fires when regular_hours is over the limit (W2)
# ---------------------------------------------------------------------------


async def test_c_reg_fires_when_regular_hours_over_limit() -> None:
    """regular_hours=41 on a W2 placement exceeds the 40.0 limit → C_REG candidate."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("0"), total_hours=Decimal("41"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)  # no variance history

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    alert_types = [r.alert_type for r in results]
    assert "C_REG" in alert_types

    reg_candidate = next(r for r in results if r.alert_type == "C_REG")
    assert isinstance(reg_candidate, AlertCandidate)
    assert reg_candidate.severity == "HIGH"
    assert reg_candidate.placement_id == placement_id
    assert reg_candidate.tenant_id == ctx.tenant_id
    assert reg_candidate.period_end_date == _PERIOD_END


# ---------------------------------------------------------------------------
# Test 2 — C_REG does NOT fire when regular_hours is exactly at the limit
# ---------------------------------------------------------------------------


async def test_c_reg_no_fire_at_exact_limit() -> None:
    """regular_hours=40.0 exactly at the limit does not trigger (threshold is exclusive)."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("40.0"), ot_hours=Decimal("0"), total_hours=Decimal("40.0"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert all(r.alert_type != "C_REG" for r in results), (
        "C_REG must not fire when regular_hours equals the limit exactly (exclusive threshold)"
    )


# ---------------------------------------------------------------------------
# Test 3 — C_REG skips when employment_type is NULL
# ---------------------------------------------------------------------------


async def test_c_reg_skips_null_employment_type() -> None:
    """employment_type=None → C_REG check is skipped with an INFO log (no error, no alert)."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("45"), ot_hours=Decimal("0"), total_hours=Decimal("45"))
    pl = _make_placement_row(employment_type=None)
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert all(r.alert_type != "C_REG" for r in results), (
        "C_REG must not fire when employment_type is NULL"
    )


# ---------------------------------------------------------------------------
# Test 4 — C_REG skips non-W2 employment types
# ---------------------------------------------------------------------------


async def test_c_reg_skips_non_w2() -> None:
    """employment_type='1099' is not W2 → C_REG is skipped silently."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("50"), ot_hours=Decimal("0"), total_hours=Decimal("50"))
    pl = _make_placement_row(employment_type="1099")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert all(r.alert_type != "C_REG" for r in results), (
        "C_REG must not fire for non-W2 employment types"
    )


# ---------------------------------------------------------------------------
# Test 5 — C_OT fires when ot_hours is over the limit (W2)
# ---------------------------------------------------------------------------


async def test_c_ot_fires_when_ot_hours_over_limit() -> None:
    """ot_hours=17 on a W2 placement exceeds the 16.0 limit → C_OT candidate."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("40"), ot_hours=Decimal("17"), total_hours=Decimal("57"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    alert_types = [r.alert_type for r in results]
    assert "C_OT" in alert_types

    ot_candidate = next(r for r in results if r.alert_type == "C_OT")
    assert ot_candidate.severity == "HIGH"
    assert ot_candidate.placement_id == placement_id
    assert ot_candidate.tenant_id == ctx.tenant_id
    assert ot_candidate.period_end_date == _PERIOD_END


# ---------------------------------------------------------------------------
# Test 6 — C_OT does NOT fire when ot_hours is exactly at the limit
# ---------------------------------------------------------------------------


async def test_c_ot_no_fire_at_exact_limit() -> None:
    """ot_hours=16.0 exactly at the limit does not trigger (threshold is exclusive)."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("40"), ot_hours=Decimal("16.0"), total_hours=Decimal("56"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert all(r.alert_type != "C_OT" for r in results), (
        "C_OT must not fire when ot_hours equals the limit exactly (exclusive threshold)"
    )


# ---------------------------------------------------------------------------
# Test 7 — C_OT skips when employment_type is NULL
# ---------------------------------------------------------------------------


async def test_c_ot_skips_null_employment_type() -> None:
    """employment_type=None → C_OT check is skipped (same NULL handling as C_REG)."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("40"), ot_hours=Decimal("20"), total_hours=Decimal("60"))
    pl = _make_placement_row(employment_type=None)
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert all(r.alert_type != "C_OT" for r in results), (
        "C_OT must not fire when employment_type is NULL"
    )


# ---------------------------------------------------------------------------
# Test 8 — C_TOTAL fires for any employment_type (including NULL)
# ---------------------------------------------------------------------------


async def test_c_total_fires_for_any_employment_type() -> None:
    """total_hours=61 with employment_type=None still triggers C_TOTAL (no type restriction)."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("40"), ot_hours=Decimal("21"), total_hours=Decimal("61"))
    pl = _make_placement_row(employment_type=None)
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    alert_types = [r.alert_type for r in results]
    assert "C_TOTAL" in alert_types

    total_candidate = next(r for r in results if r.alert_type == "C_TOTAL")
    assert total_candidate.severity == "HIGH"


# ---------------------------------------------------------------------------
# Test 9 — C_TOTAL does NOT fire when total_hours is exactly at the limit
# ---------------------------------------------------------------------------


async def test_c_total_no_fire_at_exact_limit() -> None:
    """total_hours=60.0 exactly at the limit does not trigger (threshold is exclusive)."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("40"), ot_hours=Decimal("16"), total_hours=Decimal("60.0"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert all(r.alert_type != "C_TOTAL" for r in results), (
        "C_TOTAL must not fire when total_hours equals the limit exactly (exclusive threshold)"
    )


# ---------------------------------------------------------------------------
# Test 10 — C_VARIANCE fires when deviation exceeds tolerance
# ---------------------------------------------------------------------------


async def test_c_variance_fires_when_deviation_exceeds_tolerance() -> None:
    """actual=72, expected=50 → deviation 44% > 20% tolerance → C_VARIANCE fires."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    # total_hours=72; no REG/OT/TOTAL limit breach to keep this test focused.
    ts = _make_timesheet_row(regular_hours=Decimal("40"), ot_hours=Decimal("16"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    # expected=50; deviation = |72 - 50| / 50 = 0.44 > 0.20
    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    alert_types = [r.alert_type for r in results]
    assert "C_VARIANCE" in alert_types


# ---------------------------------------------------------------------------
# Test 11 — C_VARIANCE does NOT fire when deviation is exactly at tolerance
# ---------------------------------------------------------------------------


async def test_c_variance_no_fire_at_exact_tolerance() -> None:
    """Deviation exactly at 20% does not trigger (threshold is exclusive).

    actual=60, expected=50 → deviation = |60-50|/50 = 0.20 exactly → no alert.
    """
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("40"), ot_hours=Decimal("10"), total_hours=Decimal("60"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    # deviation = |60 - 50| / 50 = 0.20 exactly — exclusive threshold, must not fire
    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert all(r.alert_type != "C_VARIANCE" for r in results), (
        "C_VARIANCE must not fire when deviation equals the tolerance exactly (exclusive threshold)"
    )


# ---------------------------------------------------------------------------
# Test 12 — C_VARIANCE does not fire when benchmark returns None
# ---------------------------------------------------------------------------


async def test_c_variance_no_fire_when_benchmark_returns_none() -> None:
    """benchmark.get_expected returning None means insufficient history → skip C_VARIANCE."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("40"), ot_hours=Decimal("15"), total_hours=Decimal("80"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert all(r.alert_type != "C_VARIANCE" for r in results), (
        "C_VARIANCE must not fire when benchmark.get_expected returns None"
    )


# ---------------------------------------------------------------------------
# Test 13 — C_VARIANCE severity is MEDIUM (not HIGH like the other subtypes)
# ---------------------------------------------------------------------------


async def test_c_variance_severity_is_medium() -> None:
    """C_VARIANCE candidates must carry severity='MEDIUM', not 'HIGH'."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    # total_hours=72, expected=50 → 44% deviation > 20% tolerance
    ts = _make_timesheet_row(regular_hours=Decimal("30"), ot_hours=Decimal("10"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="1099")  # non-W2 so only VARIANCE fires
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    variance_candidates = [r for r in results if r.alert_type == "C_VARIANCE"]
    assert len(variance_candidates) == 1
    assert variance_candidates[0].severity == "MEDIUM", (
        f"C_VARIANCE must have severity='MEDIUM', got {variance_candidates[0].severity!r}"
    )


# ---------------------------------------------------------------------------
# Test 14 — C_REG and C_OT both fire when both are over limit (W2)
# ---------------------------------------------------------------------------


async def test_c_reg_and_ot_both_fire() -> None:
    """regular_hours=41 AND ot_hours=17 on W2 → two candidates [C_REG, C_OT]."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("17"), total_hours=Decimal("58"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    alert_types = [r.alert_type for r in results]
    assert "C_REG" in alert_types, "C_REG should fire when regular_hours=41"
    assert "C_OT" in alert_types, "C_OT should fire when ot_hours=17"


# ---------------------------------------------------------------------------
# Test 15 — All four subtypes fire simultaneously
# ---------------------------------------------------------------------------


async def test_c_all_four_fire() -> None:
    """All four conditions met at once → 4 distinct AlertCandidates returned."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    # regular=41 (>40), ot=17 (>16), total=72 (>60), variance=44% (>20%)
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("17"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    # expected=50; |72-50|/50 = 0.44 > 0.20
    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    alert_types = {r.alert_type for r in results}
    assert alert_types == {"C_REG", "C_OT", "C_TOTAL", "C_VARIANCE"}, (
        f"Expected all four C subtypes, got: {alert_types}"
    )
    assert len(results) == 4, f"Expected exactly 4 candidates, got {len(results)}"


# ---------------------------------------------------------------------------
# Test 16 — Per-subtype suppression: has_active_suppression on C_REG only
# ---------------------------------------------------------------------------


async def test_c_suppressed_by_exception_per_type() -> None:
    """has_active_suppression=True for C_REG only → C_REG absent, other subtypes still checked.

    The suppression helpers are called per-subtype. Suppressing C_REG must not
    suppress C_OT, C_TOTAL, or C_VARIANCE.
    """
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    # All four conditions are over limit so without suppression all four would fire.
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("17"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=Decimal("50"))

    def _suppression_side_effect(session: Any, tenant_id: Any, placement_id_arg: Any, period_end: Any, alert_type: str) -> bool:
        # Only C_REG is suppressed.
        return alert_type == "C_REG"

    suppression_mock = AsyncMock(side_effect=_suppression_side_effect)

    with (
        patch(_HAS_SUPPRESSION, new=suppression_mock),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    alert_types = {r.alert_type for r in results}
    assert "C_REG" not in alert_types, "C_REG should be suppressed"
    # The other three must still be present.
    assert "C_OT" in alert_types, "C_OT should not be suppressed"
    assert "C_TOTAL" in alert_types, "C_TOTAL should not be suppressed"
    assert "C_VARIANCE" in alert_types, "C_VARIANCE should not be suppressed"


# ---------------------------------------------------------------------------
# Test 17 — Per-subtype suppression: has_open_alert_for_period on C_TOTAL only
# ---------------------------------------------------------------------------


async def test_c_suppressed_by_open_alert_per_type() -> None:
    """has_open_alert_for_period=True for C_TOTAL only → C_TOTAL suppressed, others not.

    Open-alert suppression is also per-subtype; a C_TOTAL open alert must not
    suppress C_REG, C_OT, or C_VARIANCE.
    """
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("17"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=Decimal("50"))

    def _open_alert_side_effect(session: Any, tenant_id: Any, placement_id_arg: Any, period_end: Any, alert_type: str) -> bool:
        # Only C_TOTAL has an open alert.
        return alert_type == "C_TOTAL"

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(side_effect=_open_alert_side_effect)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    alert_types = {r.alert_type for r in results}
    assert "C_TOTAL" not in alert_types, "C_TOTAL should be suppressed by open alert"
    assert "C_REG" in alert_types, "C_REG should not be suppressed"
    assert "C_OT" in alert_types, "C_OT should not be suppressed"
    assert "C_VARIANCE" in alert_types, "C_VARIANCE should not be suppressed"


# ---------------------------------------------------------------------------
# Test 18 — 'c' in disabled_detectors disables ALL C subtypes, no DB calls
# ---------------------------------------------------------------------------


async def test_c_disabled_by_config() -> None:
    """'c' in disabled_detectors → returns [] immediately with zero DB queries.

    The lowercase string 'c' disables all four subtypes at once. No DB queries
    or suppression checks should be made.
    """
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx(disabled_detectors=frozenset({"c"}))
    placement_id = _placement_id()
    benchmark = _make_benchmark(expected=Decimal("50"))

    suppression_mock = AsyncMock(return_value=False)
    open_alert_mock = AsyncMock(return_value=False)

    with (
        patch(_HAS_SUPPRESSION, new=suppression_mock),
        patch(_HAS_OPEN_ALERT, new=open_alert_mock),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert results == []
    ctx.session.execute.assert_not_called()
    suppression_mock.assert_not_called()
    open_alert_mock.assert_not_called()
    benchmark.get_expected.assert_not_called()


# ---------------------------------------------------------------------------
# Test 19 — No timesheet for the period → returns []
# ---------------------------------------------------------------------------


async def test_c_no_timesheet_for_period() -> None:
    """When no timesheet row exists for (placement_id, week_ending), return [].

    There is nothing to evaluate — no thresholds can be breached.
    """
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    # Timesheet query returns None; placement row still provided.
    _session_returns(ctx, timesheet_row=None, placement_row=_make_placement_row(employment_type="W2"))

    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert results == [], (
        "detect_c must return [] when no timesheet exists for the period"
    )


# ---------------------------------------------------------------------------
# Test 20 — trigger_context contains required keys for limit-breach subtypes
# ---------------------------------------------------------------------------


async def test_c_trigger_context_contains_required_keys() -> None:
    """Each limit-breach candidate's trigger_context must contain:
      - 'alert_subtype' (identifies which subtype fired)
      - 'actual_hours'  (the value that exceeded the threshold)
      - 'limit'         (the configured threshold for that subtype)

    This contract allows downstream nodes to render intelligible audit events.
    """
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    # Breach REG, OT, and TOTAL simultaneously; exclude variance for simplicity.
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("17"), total_hours=Decimal("65"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=None)  # skip variance

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    limit_breach_types = {"C_REG", "C_OT", "C_TOTAL"}
    for candidate in results:
        if candidate.alert_type in limit_breach_types:
            tc = candidate.trigger_context
            assert "alert_subtype" in tc, (
                f"{candidate.alert_type} trigger_context missing 'alert_subtype' key. Got: {tc}"
            )
            assert "actual_hours" in tc, (
                f"{candidate.alert_type} trigger_context missing 'actual_hours' key. Got: {tc}"
            )
            assert "limit" in tc, (
                f"{candidate.alert_type} trigger_context missing 'limit' key. Got: {tc}"
            )


# ---------------------------------------------------------------------------
# Test 21 — C_VARIANCE trigger_context has 'expected_hours' key
# ---------------------------------------------------------------------------


async def test_c_variance_trigger_context_has_expected_hours() -> None:
    """C_VARIANCE trigger_context must contain 'expected_hours' in addition to
    'alert_subtype', 'actual_hours', and 'limit' (the tolerance in this case).

    Without expected_hours the HITL dashboard cannot display a useful comparison.
    """
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    # Use non-W2 so only VARIANCE fires, keeping the assertion focused.
    ts = _make_timesheet_row(regular_hours=Decimal("30"), ot_hours=Decimal("10"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="1099")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    # |72 - 50| / 50 = 0.44 > 0.20
    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    variance_candidates = [r for r in results if r.alert_type == "C_VARIANCE"]
    assert len(variance_candidates) == 1, (
        "Expected exactly one C_VARIANCE candidate. "
        f"Got alert_types: {[r.alert_type for r in results]}"
    )

    tc = variance_candidates[0].trigger_context
    assert "expected_hours" in tc, (
        f"C_VARIANCE trigger_context must contain 'expected_hours'. Got keys: {list(tc.keys())}"
    )
    assert "actual_hours" in tc, (
        f"C_VARIANCE trigger_context must contain 'actual_hours'. Got keys: {list(tc.keys())}"
    )
    assert "alert_subtype" in tc, (
        f"C_VARIANCE trigger_context must contain 'alert_subtype'. Got keys: {list(tc.keys())}"
    )


# ---------------------------------------------------------------------------
# Test 22 — benchmark.get_expected is called with the correct keyword args
# ---------------------------------------------------------------------------


async def test_c_variance_benchmark_called_with_correct_args() -> None:
    """benchmark.get_expected must be called with placement_id, period_end_date,
    basis, and lookback_periods matching the ctx.config values.

    This ensures the detector forwards config values faithfully rather than
    hard-coding defaults.
    """
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("30"), ot_hours=Decimal("10"), total_hours=Decimal("40"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=Decimal("40"))  # no deviation

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        await detect_c(ctx, placement_id, benchmark)

    benchmark.get_expected.assert_awaited_once()
    call_kwargs = benchmark.get_expected.call_args
    # The Protocol declares all params as keyword-only (after the bare *).
    kwargs = call_kwargs.kwargs
    assert kwargs.get("placement_id") == placement_id, (
        f"Expected placement_id={placement_id}, got {kwargs.get('placement_id')}"
    )
    assert kwargs.get("period_end_date") == _PERIOD_END, (
        f"Expected period_end_date={_PERIOD_END}, got {kwargs.get('period_end_date')}"
    )
    assert kwargs.get("lookback_periods") == ctx.config.variance_lookback_periods, (
        "lookback_periods must come from ctx.config.variance_lookback_periods"
    )
    assert kwargs.get("basis") == ctx.config.variance_comparison_basis, (
        "basis must come from ctx.config.variance_comparison_basis"
    )


# ---------------------------------------------------------------------------
# Test 23 — trigger_context values are JSON-serialisable (JSONB column)
# ---------------------------------------------------------------------------


async def test_c_trigger_context_is_json_serializable() -> None:
    """All trigger_context dicts must survive a json.dumps round-trip.

    trigger_context lands in a JSONB column. Decimal values must be converted
    to float or str before storage.
    """
    import json

    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("17"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert len(results) > 0, "At least one candidate must be produced for this test to be meaningful"
    for candidate in results:
        try:
            encoded = json.dumps(candidate.trigger_context)
            decoded = json.loads(encoded)
            assert isinstance(decoded, dict)
        except (TypeError, ValueError) as exc:
            pytest.fail(
                f"{candidate.alert_type}.trigger_context is not JSON-serializable: {exc}\n"
                f"Context: {candidate.trigger_context!r}"
            )


# ---------------------------------------------------------------------------
# Test 24 — period_end_date on every candidate equals ctx.as_of_date
# ---------------------------------------------------------------------------


async def test_c_period_end_date_equals_as_of_date() -> None:
    """Every AlertCandidate produced by detect_c must have period_end_date == ctx.as_of_date."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("17"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert len(results) > 0
    for candidate in results:
        assert candidate.period_end_date == ctx.as_of_date, (
            f"{candidate.alert_type}.period_end_date={candidate.period_end_date!r} "
            f"!= ctx.as_of_date={ctx.as_of_date!r}"
        )


# ---------------------------------------------------------------------------
# Test 25 — detect_c returns [] when all candidates are suppressed
# ---------------------------------------------------------------------------


async def test_c_returns_empty_list_when_all_suppressed() -> None:
    """When every subtype is independently suppressed, detect_c returns []."""
    from src.agent.detectors.c import detect_c

    ctx = _make_ctx()
    placement_id = _placement_id()
    ts = _make_timesheet_row(regular_hours=Decimal("41"), ot_hours=Decimal("17"), total_hours=Decimal("72"))
    pl = _make_placement_row(employment_type="W2")
    _session_returns(ctx, timesheet_row=ts, placement_row=pl)

    benchmark = _make_benchmark(expected=Decimal("50"))

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=True)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_c(ctx, placement_id, benchmark)

    assert results == [], (
        "detect_c must return [] when has_active_suppression=True for all subtypes"
    )
