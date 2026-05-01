"""Unit tests for src/agent/nodes/wait_for_reply.py

Spec: CLAUDE.md — pauses the graph and enqueues an SLA timer via
schedule_sla_timer, then transitions agent_alerts.state to 'WAITING_REPLY'.

Behaviour under test:
  - Reads state["alert_id"], state["tenant_id"]
  - Computes fire_at = now(UTC) + timedelta(minutes=sla_minutes) where
    sla_minutes defaults to 1440 (24 h) when not supplied in state
  - Calls await schedule_sla_timer(state["alert_id"], fire_at)
  - Updates agent_alerts.state to 'WAITING_REPLY' via DB
  - Writes audit event with event_type='node.wait_for_reply'
  - Returns {"alert_state": "WAITING_REPLY", "sla_fire_at": fire_at.isoformat(),
             "current_node": "wait_for_reply", "error_message": None}
  - Never raises

All network/DB/timer calls are mocked — these are pure unit tests.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest

_NODE_MODULE = "src.agent.nodes.wait_for_reply"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"
_SESSION_PATH = f"{_NODE_MODULE}.get_tenant_session"
_TIMER_PATH = f"{_NODE_MODULE}.schedule_sla_timer"

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()
_DEFAULT_SLA_MINUTES = 1440


def _base_state(**overrides) -> dict:
    state = {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "alert_state": "OPEN",
        "current_node": "send_sms",
        "retry_count": 0,
    }
    state.update(overrides)
    return state


def _make_session_ctx():
    session = MagicMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()

    @asynccontextmanager
    async def _ctx(_tenant_id):
        yield session

    return _ctx, session


# ---------------------------------------------------------------------------
# Test 1 — schedule_sla_timer called with correct alert_id
# ---------------------------------------------------------------------------


async def test_wait_for_reply_calls_schedule_sla_timer_with_alert_id() -> None:
    """schedule_sla_timer must be called once with state['alert_id']."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    timer_mock = AsyncMock()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=timer_mock),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        await wait_for_reply(state)

    timer_mock.assert_called_once()
    call_args = timer_mock.call_args
    # First positional arg (or 'alert_id' kwarg) must be the alert_id.
    args, kwargs = call_args
    actual_alert_id = kwargs.get("alert_id") or (args[0] if args else None)
    assert actual_alert_id == _ALERT_ID


async def test_wait_for_reply_schedule_sla_timer_receives_datetime_fire_at() -> None:
    """The second argument to schedule_sla_timer must be a datetime instance."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    timer_mock = AsyncMock()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=timer_mock),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        await wait_for_reply(state)

    args, kwargs = timer_mock.call_args
    fire_at = kwargs.get("fire_at") or (args[1] if len(args) > 1 else None)
    assert isinstance(fire_at, datetime), (
        f"Expected datetime for fire_at, got {type(fire_at)}"
    )


# ---------------------------------------------------------------------------
# Test 2 — sla_fire_at in returned dict is ISO string ~24 h in the future
# ---------------------------------------------------------------------------


async def test_wait_for_reply_sla_fire_at_is_iso_string() -> None:
    """sla_fire_at in the returned dict must be an ISO-formatted datetime string."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await wait_for_reply(state)

    assert "sla_fire_at" in result
    assert isinstance(result["sla_fire_at"], str)
    parsed = datetime.fromisoformat(result["sla_fire_at"])
    assert isinstance(parsed, datetime)


async def test_wait_for_reply_sla_fire_at_defaults_to_24h_from_now() -> None:
    """Default SLA is 1440 minutes; fire_at should be ~24 h in the future."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    state = _base_state()
    before = datetime.now(timezone.utc)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await wait_for_reply(state)

    after = datetime.now(timezone.utc)
    fire_at_raw = result["sla_fire_at"]
    fire_at = datetime.fromisoformat(fire_at_raw)
    if fire_at.tzinfo is None:
        fire_at = fire_at.replace(tzinfo=timezone.utc)

    expected_min = before + timedelta(minutes=_DEFAULT_SLA_MINUTES)
    expected_max = after + timedelta(minutes=_DEFAULT_SLA_MINUTES)
    assert expected_min <= fire_at <= expected_max, (
        f"fire_at={fire_at!r} not in expected window "
        f"[{expected_min!r}, {expected_max!r}]"
    )


# ---------------------------------------------------------------------------
# Test 3 — alert_state returned is 'WAITING_REPLY'
# ---------------------------------------------------------------------------


async def test_wait_for_reply_returns_waiting_reply_alert_state() -> None:
    """Returned dict must have alert_state='WAITING_REPLY'."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await wait_for_reply(state)

    assert result["alert_state"] == "WAITING_REPLY"


async def test_wait_for_reply_sets_current_node() -> None:
    """current_node in returned dict must be 'wait_for_reply'."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await wait_for_reply(state)

    assert result.get("current_node") == "wait_for_reply"


async def test_wait_for_reply_error_message_is_none_on_success() -> None:
    """error_message must be None on the happy path."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await wait_for_reply(state)

    assert result.get("error_message") is None


# ---------------------------------------------------------------------------
# Test 4 — audit event written
# ---------------------------------------------------------------------------


async def test_wait_for_reply_writes_audit_event_once() -> None:
    """write_audit_event must be called exactly once."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    audit_mock = AsyncMock()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await wait_for_reply(state)

    audit_mock.assert_called_once()


async def test_wait_for_reply_audit_event_type_is_correct() -> None:
    """The audit event_type must be 'node.wait_for_reply'."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    audit_mock = AsyncMock()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await wait_for_reply(state)

    _assert_audit_event_type(audit_mock, "node.wait_for_reply")


# ---------------------------------------------------------------------------
# Test 5 — exception → error dict, never raises
# ---------------------------------------------------------------------------


async def test_wait_for_reply_timer_exception_returns_error_dict() -> None:
    """A schedule_sla_timer failure must be caught and returned as error_message."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock(side_effect=RuntimeError("SQS unavailable"))),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await wait_for_reply(state)

    assert result.get("error_message") is not None
    assert "SQS unavailable" in result["error_message"]


async def test_wait_for_reply_never_raises_on_db_error() -> None:
    """DB failure must not propagate — returns error dict."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    error_session = MagicMock()
    error_session.execute = AsyncMock(side_effect=Exception("db gone"))

    @asynccontextmanager
    async def _error_ctx(_tid):
        yield error_session

    state = _base_state()

    with (
        patch(_SESSION_PATH, new=_error_ctx),
        patch(_TIMER_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await wait_for_reply(state)

    assert isinstance(result, dict)


async def test_wait_for_reply_never_raises_even_on_unexpected_error() -> None:
    """An unexpected exception anywhere in wait_for_reply must not propagate."""
    from src.agent.nodes.wait_for_reply import wait_for_reply

    ctx, _session = _make_session_ctx()
    state = _base_state()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_TIMER_PATH, new=AsyncMock(side_effect=ValueError("unexpected"))),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await wait_for_reply(state)  # must not raise

    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _assert_audit_event_type(mock: AsyncMock, expected_type: str) -> None:
    assert mock.called, "write_audit_event was not called"
    args, kwargs = mock.call_args
    event_type_value = kwargs.get("event_type") or (args[2] if len(args) > 2 else None)
    assert event_type_value == expected_type, (
        f"Expected event_type={expected_type!r}, got {event_type_value!r}"
    )
