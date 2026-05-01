"""Unit tests for src/agent/nodes/confirm_intent.py

Spec reference: CLAUDE.md hard rule #4
  "Agents never take irreversible actions without an explicit recheck step.
   Every Bullhorn write is preceded by confirm_intent."

Behavior under test:
  - On success: sets confirm_intent_confirmed=True, clears error_message,
    writes audit event with event_type='node.confirm_intent'.
  - When state already carries an error_message: short-circuits with
    confirm_intent_confirmed=False, propagates the error, does NOT open a session.
  - On unexpected exception: returns an error dict, never raises.

All DB interaction is mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agent.state import TimeAnomalyAlertState

# ---------------------------------------------------------------------------
# Module-level patch targets
# ---------------------------------------------------------------------------

_MODULE = "src.agent.nodes.confirm_intent"
_WRITE_AUDIT = f"{_MODULE}.write_audit_event"
_GET_SESSION = f"{_MODULE}.get_tenant_session"

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

TENANT_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
ALERT_ID = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
PLACEMENT_ID = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")


def _base_state(**overrides: Any) -> TimeAnomalyAlertState:
    state: TimeAnomalyAlertState = {
        "alert_id": ALERT_ID,
        "tenant_id": TENANT_ID,
        "placement_id": PLACEMENT_ID,
        "period_end_date": date(2025, 4, 27),
        "alert_type": "A1",
        "severity": "MEDIUM",
        "alert_state": "DETECTED",
        "retry_count": 0,
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


def _make_session_cm() -> MagicMock:
    """Return a mock async context manager yielding a mock AsyncSession."""
    session = MagicMock()
    session.commit = AsyncMock(return_value=None)

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


# ---------------------------------------------------------------------------
# Test 1 — confirm_intent_confirmed=True on clean state
# ---------------------------------------------------------------------------


async def test_confirm_intent_sets_confirmed_true_on_success() -> None:
    """With no prior error, confirm_intent must return confirm_intent_confirmed=True."""
    from src.agent.nodes.confirm_intent import confirm_intent

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await confirm_intent(state)

    assert result["confirm_intent_confirmed"] is True


# ---------------------------------------------------------------------------
# Test 2 — current_node is stamped on success
# ---------------------------------------------------------------------------


async def test_confirm_intent_sets_current_node_on_success() -> None:
    """The node must stamp current_node='confirm_intent' in its return dict."""
    from src.agent.nodes.confirm_intent import confirm_intent

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await confirm_intent(state)

    assert result["current_node"] == "confirm_intent"


# ---------------------------------------------------------------------------
# Test 3 — error_message is None on success
# ---------------------------------------------------------------------------


async def test_confirm_intent_clears_error_message_on_success() -> None:
    """confirm_intent must explicitly return error_message=None when it succeeds."""
    from src.agent.nodes.confirm_intent import confirm_intent

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await confirm_intent(state)

    assert result.get("error_message") is None


# ---------------------------------------------------------------------------
# Test 4 — prior error_message causes confirm_intent_confirmed=False
# ---------------------------------------------------------------------------


async def test_confirm_intent_short_circuits_on_prior_error() -> None:
    """If state already has an error_message, confirm_intent must return
    confirm_intent_confirmed=False without opening a DB session."""
    from src.agent.nodes.confirm_intent import confirm_intent

    prior_error = "upstream node failed"
    state = _base_state(error_message=prior_error)

    with (
        patch(_GET_SESSION) as mock_session,
        patch(_WRITE_AUDIT, new=AsyncMock()) as mock_audit,
    ):
        result = await confirm_intent(state)

    assert result["confirm_intent_confirmed"] is False
    assert result["error_message"] == prior_error
    assert result["current_node"] == "confirm_intent"
    # Session and audit must NOT be called when there is a prior error.
    mock_session.assert_not_called()
    mock_audit.assert_not_called()


# ---------------------------------------------------------------------------
# Test 5 — audit event written with correct event_type
# ---------------------------------------------------------------------------


async def test_confirm_intent_writes_audit_event_with_correct_type() -> None:
    """write_audit_event must be called exactly once with event_type='node.confirm_intent'."""
    from src.agent.nodes.confirm_intent import confirm_intent

    state = _base_state()
    session_cm = _make_session_cm()
    audit_mock = AsyncMock()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=audit_mock),
    ):
        await confirm_intent(state)

    audit_mock.assert_called_once()
    call_args, call_kwargs = audit_mock.call_args
    all_values = list(call_args) + list(call_kwargs.values())
    assert "node.confirm_intent" in all_values, (
        f"write_audit_event not called with event_type='node.confirm_intent'. "
        f"Call: {audit_mock.call_args}"
    )


# ---------------------------------------------------------------------------
# Test 6 — exception inside node body returns error dict, never raises
# ---------------------------------------------------------------------------


async def test_confirm_intent_exception_returns_error_dict() -> None:
    """If an unexpected exception is raised while opening the session, it must be
    caught and returned as an error dict — the node must NEVER propagate exceptions."""
    from src.agent.nodes.confirm_intent import confirm_intent

    state = _base_state()
    broken_cm = MagicMock()
    broken_cm.__aenter__ = AsyncMock(side_effect=RuntimeError("database exploded"))
    broken_cm.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(_GET_SESSION, return_value=broken_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await confirm_intent(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "confirm_intent"


# ---------------------------------------------------------------------------
# Test 7 — never raises even when audit itself fails
# ---------------------------------------------------------------------------


async def test_confirm_intent_never_raises_even_on_audit_failure() -> None:
    """Even if write_audit_event itself raises, the node must swallow the
    exception and return an error dict."""
    from src.agent.nodes.confirm_intent import confirm_intent

    state = _base_state()
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock(side_effect=Exception("audit table gone"))),
    ):
        result = await confirm_intent(state)

    assert "error_message" in result
    assert result["current_node"] == "confirm_intent"
