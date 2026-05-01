"""Unit tests for the A1 (first-miss) detector.

Spec reference: docs/brd/detector-spec.md — Group A, Detector A1.

Trigger:
  No timesheet exists for the placement + period, OR a timesheet exists with
  status 'New' or 'Draft' and zero/null hours.

First-miss qualifier:
  The PREVIOUS pay period must NOT also be missing.  If it is, this is A2
  territory — A1 silently returns [].

Suppression (checked in this order, short-circuit on first hit):
  1. 'a1' in ctx.config.disabled_detectors         → return []
  2. has_active_suppression(...)                    → return []
  3. has_open_alert_for_period(...)                 → return []

Output:
  One AlertCandidate with alert_type='A1', severity='MEDIUM'.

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
# Helpers
# ---------------------------------------------------------------------------

_HELPERS_MODULE = "src.agent.detectors._helpers"
_HAS_OPEN_ALERT = f"{_HELPERS_MODULE}.has_open_alert_for_period"
_HAS_SUPPRESSION = f"{_HELPERS_MODULE}.has_active_suppression"

# The period the detector is scanning (ctx.as_of_date == period end date).
_PERIOD_END = date(2025, 4, 27)
# Previous period end — one week back (weekly cycle assumed for testing).
_PREV_PERIOD_END = date(2025, 4, 20)


def _make_ctx(
    *,
    disabled_detectors: frozenset[str] | None = None,
    as_of_date: date = _PERIOD_END,
) -> DetectContext:
    """Build a DetectContext with a mocked AsyncSession."""
    config = TimeAnomalyConfig(
        disabled_detectors=disabled_detectors if disabled_detectors is not None else frozenset()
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


def _session_returns_timesheet(ctx: DetectContext, row: Any | None) -> None:
    """Configure ctx.session.execute so it returns `row` for the current-period query
    and None for the previous-period query (i.e. previous period has a timesheet).

    Call order:
      1st execute → current period timesheet check
      2nd execute → previous period timesheet check (only reached if current is missing/draft-zero)
    """
    current_result = MagicMock()
    current_result.fetchone.return_value = row

    # For the "previous period" query we return a row (meaning a timesheet exists there),
    # so A1 is NOT in A2 territory.
    prev_row = _make_timesheet_row(status="Submitted", hours=Decimal("40.0"))
    prev_result = MagicMock()
    prev_result.fetchone.return_value = prev_row

    ctx.session.execute.side_effect = [current_result, prev_result]


def _session_returns_no_timesheet_both_periods(ctx: DetectContext) -> None:
    """Both current AND previous periods have no timesheet → A2 territory, A1 skips."""
    no_row_result = MagicMock()
    no_row_result.fetchone.return_value = None
    ctx.session.execute.side_effect = [no_row_result, no_row_result]


# ---------------------------------------------------------------------------
# Test 1 — fires when no timesheet exists for the period
# ---------------------------------------------------------------------------


async def test_a1_fires_when_timesheet_missing() -> None:
    """A missing timesheet with no suppression yields one A1 MEDIUM alert."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    _session_returns_timesheet(ctx, row=None)  # no timesheet for current period

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert len(results) == 1
    candidate = results[0]
    assert isinstance(candidate, AlertCandidate)
    assert candidate.alert_type == "A1"
    assert candidate.severity == "MEDIUM"
    assert candidate.placement_id == placement_id
    assert candidate.tenant_id == ctx.tenant_id
    assert candidate.period_end_date == _PERIOD_END


# ---------------------------------------------------------------------------
# Test 2 — fires when timesheet is Draft with zero hours
# ---------------------------------------------------------------------------


async def test_a1_fires_when_timesheet_is_draft_zero_hours() -> None:
    """A Draft timesheet with total_hours=0 is treated the same as absent."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    draft_row = _make_timesheet_row(status="Draft", hours=Decimal("0"))
    _session_returns_timesheet(ctx, row=draft_row)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert len(results) == 1
    assert results[0].alert_type == "A1"
    assert results[0].severity == "MEDIUM"


async def test_a1_fires_when_timesheet_is_new_null_hours() -> None:
    """A New timesheet with total_hours=None is also treated as a miss."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    new_row = _make_timesheet_row(status="New", hours=None)
    _session_returns_timesheet(ctx, row=new_row)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert len(results) == 1
    assert results[0].alert_type == "A1"


# ---------------------------------------------------------------------------
# Test 3 — no fire when a valid submitted timesheet exists
# ---------------------------------------------------------------------------


async def test_a1_no_fire_when_timesheet_submitted() -> None:
    """A Submitted timesheet with non-zero hours means no anomaly — returns []."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    submitted_row = _make_timesheet_row(status="Submitted", hours=Decimal("40.0"))

    # Only the current-period query is needed; detector should short-circuit.
    current_result = MagicMock()
    current_result.fetchone.return_value = submitted_row
    ctx.session.execute.side_effect = [current_result]

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert results == []


async def test_a1_no_fire_when_timesheet_approved() -> None:
    """An Approved timesheet is not a miss either."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    approved_row = _make_timesheet_row(status="Approved", hours=Decimal("38.5"))

    current_result = MagicMock()
    current_result.fetchone.return_value = approved_row
    ctx.session.execute.side_effect = [current_result]

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert results == []


# ---------------------------------------------------------------------------
# Test 4 — no fire when previous period is ALSO missing (A2 territory)
# ---------------------------------------------------------------------------


async def test_a1_no_fire_when_previous_period_also_missing() -> None:
    """If the previous period also has no timesheet, this is A2 territory — A1 returns []."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    _session_returns_no_timesheet_both_periods(ctx)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert results == []


async def test_a1_no_fire_when_previous_period_has_draft_zero_hours() -> None:
    """Previous period Draft with zero hours also counts as 'missing' for A2 qualification."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()

    # Current period: no timesheet.
    current_result = MagicMock()
    current_result.fetchone.return_value = None

    # Previous period: Draft with 0 hours — also a miss → A2 territory.
    prev_draft = _make_timesheet_row(status="Draft", hours=Decimal("0"))
    prev_result = MagicMock()
    prev_result.fetchone.return_value = prev_draft

    ctx.session.execute.side_effect = [current_result, prev_result]

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert results == []


# ---------------------------------------------------------------------------
# Test 5 — suppressed by exception_registry entry
# ---------------------------------------------------------------------------


async def test_a1_suppressed_by_exception() -> None:
    """has_active_suppression returning True causes detect_a1 to return []."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    # Timesheet is missing — would otherwise fire.
    _session_returns_timesheet(ctx, row=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=True)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert results == []


async def test_a1_suppressed_by_exception_does_not_check_open_alert() -> None:
    """When suppression is active, has_open_alert_for_period must not be called
    (suppression check comes first and short-circuits)."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    _session_returns_timesheet(ctx, row=None)

    open_alert_mock = AsyncMock(return_value=False)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=True)),
        patch(_HAS_OPEN_ALERT, new=open_alert_mock),
    ):
        results = await detect_a1(ctx, placement_id)

    assert results == []
    open_alert_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Test 6 — suppressed by an open alert for the same period
# ---------------------------------------------------------------------------


async def test_a1_suppressed_by_open_alert() -> None:
    """has_open_alert_for_period returning True causes detect_a1 to return []."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    _session_returns_timesheet(ctx, row=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=True)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert results == []


async def test_a1_open_alert_check_uses_correct_alert_type() -> None:
    """The open-alert check must be called with alert_type='A1' specifically,
    not a different type — cross-type suppression is not permitted."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    _session_returns_timesheet(ctx, row=None)

    open_alert_mock = AsyncMock(return_value=True)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=open_alert_mock),
    ):
        await detect_a1(ctx, placement_id)

    # Ensure it was called with alert_type='A1'.
    call_kwargs = open_alert_mock.call_args
    # accept both positional and keyword call styles
    args, kwargs = call_kwargs
    all_args = list(args) + list(kwargs.values())
    assert "A1" in all_args, (
        f"has_open_alert_for_period was not called with alert_type='A1'. "
        f"Call args: {call_kwargs}"
    )


# ---------------------------------------------------------------------------
# Test 7 — disabled by config (no DB calls at all)
# ---------------------------------------------------------------------------


async def test_a1_disabled_by_config() -> None:
    """'a1' in disabled_detectors must return [] immediately with zero DB queries."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx(disabled_detectors=frozenset({"a1"}))
    placement_id = _placement_id()

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)) as suppression_mock,
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)) as open_alert_mock,
    ):
        results = await detect_a1(ctx, placement_id)

    assert results == []
    # No DB interaction whatsoever — session.execute must not have been called.
    ctx.session.execute.assert_not_called()
    suppression_mock.assert_not_called()
    open_alert_mock.assert_not_called()


async def test_a1_disabled_check_is_case_sensitive() -> None:
    """Disabling 'A1' (uppercase) must NOT suppress when the key is 'a1' (lowercase).

    The spec says the disabled_detectors set contains lowercase keys. 'A1' != 'a1'.
    This test documents that the check is an exact string match on 'a1'.
    """
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx(disabled_detectors=frozenset({"A1"}))  # uppercase — should NOT suppress
    placement_id = _placement_id()
    _session_returns_timesheet(ctx, row=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    # With uppercase 'A1' in disabled_detectors, detector is NOT disabled and should fire.
    assert len(results) == 1


# ---------------------------------------------------------------------------
# Test 8 — trigger_context shape
# ---------------------------------------------------------------------------


async def test_a1_trigger_context_contains_required_keys() -> None:
    """The AlertCandidate.trigger_context dict must contain at minimum 'reason'
    and 'period_end_date' so downstream nodes can log intelligible events."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    _session_returns_timesheet(ctx, row=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert len(results) == 1
    tc = results[0].trigger_context
    assert "reason" in tc, "trigger_context must include a 'reason' key"
    assert "period_end_date" in tc, "trigger_context must include 'period_end_date' key"


async def test_a1_trigger_context_is_json_serializable() -> None:
    """trigger_context lands in a JSONB column — it must survive json.dumps round-trip."""
    import json

    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    _session_returns_timesheet(ctx, row=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert len(results) == 1
    # Must not raise.
    encoded = json.dumps(results[0].trigger_context)
    decoded = json.loads(encoded)
    assert isinstance(decoded, dict)


# ---------------------------------------------------------------------------
# Test 9 — period_start_date is populated (weekly cycle = 7 days before end)
# ---------------------------------------------------------------------------


async def test_a1_period_start_date_is_populated() -> None:
    """period_start_date must not be None — A1 knows the period window."""
    from src.agent.detectors.a1 import detect_a1

    ctx = _make_ctx()
    placement_id = _placement_id()
    _session_returns_timesheet(ctx, row=None)

    with (
        patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
        patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
    ):
        results = await detect_a1(ctx, placement_id)

    assert len(results) == 1
    assert results[0].period_start_date is not None
    # Start must be strictly before end.
    assert results[0].period_start_date < results[0].period_end_date


# ---------------------------------------------------------------------------
# Test 10 — idempotency: re-running does not change what is returned
# ---------------------------------------------------------------------------


async def test_a1_is_idempotent_when_no_suppression_state_changes() -> None:
    """Calling detect_a1 twice with the same inputs and no suppression changes
    must return the same single-candidate list both times.

    (Persistence idempotency is enforced by the UNIQUE constraint in the DB;
    this test confirms the detector itself is a pure function of its inputs.)
    """
    from src.agent.detectors.a1 import detect_a1

    placement_id = _placement_id()

    for _ in range(2):
        ctx = _make_ctx()
        _session_returns_timesheet(ctx, row=None)

        with (
            patch(_HAS_SUPPRESSION, new=AsyncMock(return_value=False)),
            patch(_HAS_OPEN_ALERT, new=AsyncMock(return_value=False)),
        ):
            results = await detect_a1(ctx, placement_id)

        assert len(results) == 1
        assert results[0].alert_type == "A1"
        assert results[0].severity == "MEDIUM"
