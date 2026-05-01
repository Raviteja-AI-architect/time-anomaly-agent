"""Unit tests for the A2 (consecutive-miss) detector.

Spec reference: docs/brd/detector-spec.md — Group A, Detector A2.

Trigger:
  Timesheet missing for N or more CONSECUTIVE pay periods, where
  N = ctx.config.consecutive_missing_threshold (default 2).

A timesheet is "missing" if:
  - No row exists for the placement + week_ending, OR
  - The row exists with status in ('New', 'Draft') AND total_hours is None or 0.

Period definition:
  Weekly. Period 0 = ctx.as_of_date; Period -1 = as_of_date - 7; etc.
  The detector checks exactly N periods. All N must be missing to fire.

Suppression (short-circuit order):
  1. 'a2' in ctx.config.disabled_detectors              → return []
  2. has_active_suppression(...)  alert_type='A2'        → return []
  3. has_open_alert_for_period(...)  alert_type='A2'     → return []

Output:
  One AlertCandidate: alert_type='A2', severity='HIGH'.

All DB interactions are mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agent.detectors.types import AlertCandidate, DetectContext, TimeAnomalyConfig

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_HELPERS_MODULE = "src.agent.detectors._helpers"
_HAS_OPEN_ALERT = f"{_HELPERS_MODULE}.has_open_alert_for_period"
_HAS_SUPPRESSION = f"{_HELPERS_MODULE}.has_active_suppression"

# Anchor date used as ctx.as_of_date for all tests.
_PERIOD_END = date(2025, 4, 27)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_ctx(
    *,
    disabled_detectors: frozenset[str] | None = None,
    as_of_date: date = _PERIOD_END,
    consecutive_missing_threshold: int = 2,
) -> DetectContext:
    """Build a DetectContext with a mocked AsyncSession."""
    config = TimeAnomalyConfig(
        disabled_detectors=(
            disabled_detectors if disabled_detectors is not None else frozenset()
        ),
        consecutive_missing_threshold=consecutive_missing_threshold,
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


def _make_timesheet_row(*, status: str, hours: Decimal | None) -> Any:
    """Return a mock row that looks like a SQLAlchemy Row with .status and .total_hours."""
    row = MagicMock()
    row.status = status
    row.total_hours = hours
    return row


def _submitted_row() -> Any:
    return _make_timesheet_row(status="Submitted", hours=Decimal("40.0"))


def _approved_row() -> Any:
    return _make_timesheet_row(status="Approved", hours=Decimal("38.0"))


def _draft_zero_row() -> Any:
    return _make_timesheet_row(status="Draft", hours=Decimal("0"))


def _new_null_row() -> Any:
    return _make_timesheet_row(status="New", hours=None)


def _build_execute_side_effect(rows: list[Any | None]) -> list[MagicMock]:
    """Wrap each row (or None) in a mock result object returned by session.execute.

    Call order mirrors the order the detector queries periods:
    rows[0] → as_of_date (most recent)
    rows[1] → as_of_date - 7
    rows[2] → as_of_date - 14
    etc.
    """
    results = []
    for row in rows:
        result = MagicMock()
        result.fetchone.return_value = row
        results.append(result)
    return results


# ---------------------------------------------------------------------------
# Test 1 — fires when two consecutive periods are missing (default threshold=2)
# ---------------------------------------------------------------------------


async def test_a2_fires_when_two_consecutive_periods_missing() -> None:
    """Default threshold=2: current period missing AND previous period missing → fires."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()  # threshold defaults to 2
    placement_id = _placement_id()

    # Both periods have no timesheet row.
    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    candidate = results[0]
    assert isinstance(candidate, AlertCandidate)
    assert candidate.alert_type == "A2"
    assert candidate.severity == "HIGH"
    assert candidate.placement_id == placement_id
    assert candidate.tenant_id == ctx.tenant_id
    assert candidate.period_end_date == _PERIOD_END


# ---------------------------------------------------------------------------
# Test 2 — fires with threshold=3 and three consecutive periods missing
# ---------------------------------------------------------------------------


async def test_a2_fires_when_threshold_3_and_three_consecutive_missing() -> None:
    """threshold=3: all three most-recent periods missing → fires once."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx(consecutive_missing_threshold=3)
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    assert results[0].alert_type == "A2"
    assert results[0].severity == "HIGH"


# ---------------------------------------------------------------------------
# Test 3 — no fire when only the current period is missing (A1 territory)
# ---------------------------------------------------------------------------


async def test_a2_no_fire_when_only_current_missing() -> None:
    """threshold=2: current period missing but the previous period is submitted → []."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    # Current: missing; Previous: submitted — streak breaks at 1, not ≥ 2.
    ctx.session.execute.side_effect = _build_execute_side_effect(
        [None, _submitted_row()]
    )

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert results == []


# ---------------------------------------------------------------------------
# Test 4 — no fire when only the previous period is missing
# ---------------------------------------------------------------------------


async def test_a2_no_fire_when_only_prev_missing() -> None:
    """threshold=2: current period submitted, previous period missing → []."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    # Current: submitted → streak is 0 consecutive from the top; no need to look further.
    ctx.session.execute.side_effect = _build_execute_side_effect(
        [_submitted_row(), None]
    )

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert results == []


# ---------------------------------------------------------------------------
# Test 5 — no fire with threshold=3 when only two consecutive periods missing
# ---------------------------------------------------------------------------


async def test_a2_no_fire_when_threshold_3_only_two_missing() -> None:
    """threshold=3: only two consecutive missing periods, third is submitted → []."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx(consecutive_missing_threshold=3)
    placement_id = _placement_id()

    # Periods: missing, missing, submitted — streak of 2, threshold is 3.
    ctx.session.execute.side_effect = _build_execute_side_effect(
        [None, None, _submitted_row()]
    )

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert results == []


# ---------------------------------------------------------------------------
# Test 6 — fires when one period is Draft/zero and current period is also missing
# ---------------------------------------------------------------------------


async def test_a2_fires_when_second_period_is_draft_zero() -> None:
    """threshold=2: current period missing + previous period is Draft with 0 hours → fires.

    A Draft-zero timesheet counts as 'missing' per the spec, so both slots in
    the consecutive window are missing and the detector should fire.
    """
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    # Current: no row; Previous: Draft with 0 hours — both count as missing.
    ctx.session.execute.side_effect = _build_execute_side_effect(
        [None, _draft_zero_row()]
    )

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    assert results[0].alert_type == "A2"
    assert results[0].severity == "HIGH"


# ---------------------------------------------------------------------------
# Test 7 — suppressed by exception_registry entry
# ---------------------------------------------------------------------------


async def test_a2_suppressed_by_exception() -> None:
    """has_active_suppression returning True causes detect_a2 to return []."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=True)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert results == []


# ---------------------------------------------------------------------------
# Test 8 — suppressed by an open alert for the same period
# ---------------------------------------------------------------------------


async def test_a2_suppressed_by_open_alert() -> None:
    """has_open_alert_for_period returning True causes detect_a2 to return []."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=True)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert results == []


# ---------------------------------------------------------------------------
# Test 9 — disabled by config (no DB calls at all)
# ---------------------------------------------------------------------------


async def test_a2_disabled_by_config() -> None:
    """'a2' in disabled_detectors must return [] immediately with zero DB queries."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx(disabled_detectors=frozenset({"a2"}))
    placement_id = _placement_id()

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)) as suppression_mock,
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)) as open_alert_mock,
    ):
        results = await detect_a2(ctx, placement_id)

    assert results == []
    ctx.session.execute.assert_not_called()
    suppression_mock.assert_not_called()
    open_alert_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Test 10 — disabled check is case-sensitive ('A2' uppercase does NOT disable)
# ---------------------------------------------------------------------------


async def test_a2_disabled_check_is_case_sensitive() -> None:
    """Disabling 'A2' (uppercase) must NOT suppress the detector — key is lowercase 'a2'.

    The spec mandates exact lowercase string matching; 'A2' != 'a2'.
    """
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx(disabled_detectors=frozenset({"A2"}))  # uppercase — should NOT suppress
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    # Uppercase 'A2' does NOT disable the detector — it should still fire.
    assert len(results) == 1


# ---------------------------------------------------------------------------
# Test 11 — alert_type is 'A2' and severity is 'HIGH'
# ---------------------------------------------------------------------------


async def test_a2_alert_type_is_A2_severity_HIGH() -> None:
    """The emitted candidate must have alert_type='A2' and severity='HIGH' exactly."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    assert results[0].alert_type == "A2"
    assert results[0].severity == "HIGH"


# ---------------------------------------------------------------------------
# Test 12 — trigger_context contains required keys
# ---------------------------------------------------------------------------


async def test_a2_trigger_context_has_required_keys() -> None:
    """trigger_context must contain 'reason', 'period_end_date', and 'consecutive_count'."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    tc = results[0].trigger_context
    assert "reason" in tc, "trigger_context must include a 'reason' key"
    assert "period_end_date" in tc, "trigger_context must include a 'period_end_date' key"
    assert "consecutive_count" in tc, "trigger_context must include a 'consecutive_count' key"


# ---------------------------------------------------------------------------
# Test 13 — trigger_context is JSON-serializable
# ---------------------------------------------------------------------------


async def test_a2_trigger_context_is_json_serializable() -> None:
    """trigger_context lands in a JSONB column — it must survive json.dumps round-trip."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    encoded = json.dumps(results[0].trigger_context)
    decoded = json.loads(encoded)
    assert isinstance(decoded, dict)


# ---------------------------------------------------------------------------
# Test 14 — period_start_date is populated and is before period_end_date
# ---------------------------------------------------------------------------


async def test_a2_period_start_date_set() -> None:
    """period_start_date must not be None and must be strictly before period_end_date."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    assert results[0].period_start_date is not None
    assert results[0].period_start_date < results[0].period_end_date


# ---------------------------------------------------------------------------
# Test 15 — detector checks exactly N periods (session called N times for timesheets)
# ---------------------------------------------------------------------------


async def test_a2_checks_exactly_N_periods() -> None:
    """With threshold=3 and all three periods missing, session.execute is called
    exactly 3 times for timesheet queries (one per period in the window)."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx(consecutive_missing_threshold=3)
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    # Exactly 3 timesheet queries — one for each period in the N-period window.
    assert ctx.session.execute.call_count == 3


# ---------------------------------------------------------------------------
# Bonus Test 16 — trigger_context.consecutive_count equals the threshold used
# ---------------------------------------------------------------------------


async def test_a2_trigger_context_consecutive_count_matches_threshold() -> None:
    """trigger_context['consecutive_count'] must equal the number of consecutive
    missing periods that triggered the alert (i.e. the configured threshold)."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx(consecutive_missing_threshold=3)
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None, None])

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    assert results[0].trigger_context["consecutive_count"] == 3


# ---------------------------------------------------------------------------
# Bonus Test 17 — open-alert suppression uses alert_type='A2' (not 'A1')
# ---------------------------------------------------------------------------


async def test_a2_open_alert_check_uses_correct_alert_type() -> None:
    """has_open_alert_for_period must be called with alert_type='A2' specifically.

    Cross-type suppression is forbidden — an open A1 alert must not suppress A2.
    """
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect([None, None])

    open_alert_mock = AsyncMock(return_value=True)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=open_alert_mock),
    ):
        await detect_a2(ctx, placement_id)

    call_kwargs = open_alert_mock.call_args
    args, kwargs = call_kwargs
    all_args = list(args) + list(kwargs.values())
    assert "A2" in all_args, (
        f"has_open_alert_for_period was not called with alert_type='A2'. "
        f"Call args: {call_kwargs}"
    )


# ---------------------------------------------------------------------------
# Bonus Test 18 — New/null-hours row counts as missing (same as Draft/zero)
# ---------------------------------------------------------------------------


async def test_a2_fires_when_both_periods_are_new_null_hours() -> None:
    """Both periods having status='New' with total_hours=None is two consecutive
    misses and must fire at threshold=2."""
    from src.agent.detectors.a2 import detect_a2

    ctx = _make_ctx()
    placement_id = _placement_id()

    ctx.session.execute.side_effect = _build_execute_side_effect(
        [_new_null_row(), _new_null_row()]
    )

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a2(ctx, placement_id)

    assert len(results) == 1
    assert results[0].alert_type == "A2"
    assert results[0].severity == "HIGH"
