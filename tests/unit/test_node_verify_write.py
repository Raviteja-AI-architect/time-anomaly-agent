"""Unit tests for src/agent/nodes/verify_write.py

Spec reference: CLAUDE.md hard rule #4
  "Every Bullhorn write is ... followed by verify_write."

Behavior under test:
  - bullhorn_write_result=None → immediate error dict, no session opened.
  - Result with changedEntityId → success, audit event written.
  - Result with id field only → success, audit event written.
  - Result with errorCode → error dict with appropriate error_message.
  - Result with errorMessage → error dict with appropriate error_message.
  - Audit event written with event_type='node.verify_write'.
  - Unexpected exception → error dict, never raises.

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

_MODULE = "src.agent.nodes.verify_write"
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
        "confirm_intent_confirmed": True,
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
# Test 1 — None result returns an error dict without touching the DB
# ---------------------------------------------------------------------------


async def test_verify_write_none_result_returns_error() -> None:
    """When bullhorn_write_result is None, verify_write must return an error dict
    and must not open a DB session."""
    from src.agent.nodes.verify_write import verify_write

    state = _base_state(bullhorn_write_result=None)

    with (
        patch(_GET_SESSION) as mock_session,
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await verify_write(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "verify_write"
    mock_session.assert_not_called()


# ---------------------------------------------------------------------------
# Test 2 — success when changedEntityId is present
# ---------------------------------------------------------------------------


async def test_verify_write_success_with_changed_entity_id() -> None:
    """A Bullhorn response containing changedEntityId is treated as success."""
    from src.agent.nodes.verify_write import verify_write

    state = _base_state(bullhorn_write_result={"changedEntityId": 12345, "changeType": "UPDATE"})
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await verify_write(state)

    assert result.get("error_message") is None
    assert result["current_node"] == "verify_write"


# ---------------------------------------------------------------------------
# Test 3 — success when id field is present (alternative BH1 response shape)
# ---------------------------------------------------------------------------


async def test_verify_write_success_with_id_field() -> None:
    """Some BH1 endpoints return {id: ...} instead of changedEntityId — still success."""
    from src.agent.nodes.verify_write import verify_write

    state = _base_state(bullhorn_write_result={"id": 99})
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await verify_write(state)

    assert result.get("error_message") is None
    assert result["current_node"] == "verify_write"


# ---------------------------------------------------------------------------
# Test 4 — error when errorCode is present in write result
# ---------------------------------------------------------------------------


async def test_verify_write_error_when_error_code_present() -> None:
    """A Bullhorn response with errorCode must produce an error dict."""
    from src.agent.nodes.verify_write import verify_write

    state = _base_state(
        bullhorn_write_result={"errorCode": 400, "errorMessage": "Bad request"}
    )
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await verify_write(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "verify_write"


# ---------------------------------------------------------------------------
# Test 5 — error when only errorMessage is present (no errorCode)
# ---------------------------------------------------------------------------


async def test_verify_write_error_when_error_message_present() -> None:
    """A response with errorMessage only (no errorCode) is still an error."""
    from src.agent.nodes.verify_write import verify_write

    state = _base_state(
        bullhorn_write_result={"errorMessage": "Something went wrong"}
    )
    session_cm = _make_session_cm()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await verify_write(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "verify_write"


# ---------------------------------------------------------------------------
# Test 6 — audit event written with correct event_type on success
# ---------------------------------------------------------------------------


async def test_verify_write_writes_audit_event_with_correct_type() -> None:
    """write_audit_event must be called exactly once with event_type='node.verify_write'."""
    from src.agent.nodes.verify_write import verify_write

    state = _base_state(bullhorn_write_result={"changedEntityId": 42})
    session_cm = _make_session_cm()
    audit_mock = AsyncMock()

    with (
        patch(_GET_SESSION, return_value=session_cm),
        patch(_WRITE_AUDIT, new=audit_mock),
    ):
        await verify_write(state)

    audit_mock.assert_called_once()
    call_args, call_kwargs = audit_mock.call_args
    all_values = list(call_args) + list(call_kwargs.values())
    assert "node.verify_write" in all_values, (
        f"write_audit_event not called with event_type='node.verify_write'. "
        f"Call: {audit_mock.call_args}"
    )


# ---------------------------------------------------------------------------
# Test 7 — exception returns error dict, never raises
# ---------------------------------------------------------------------------


async def test_verify_write_exception_returns_error_dict_never_raises() -> None:
    """An unexpected exception inside verify_write must be caught and returned
    as an error dict. The node must NEVER propagate exceptions."""
    from src.agent.nodes.verify_write import verify_write

    state = _base_state(bullhorn_write_result={"changedEntityId": 1})
    broken_cm = MagicMock()
    broken_cm.__aenter__ = AsyncMock(side_effect=RuntimeError("chaos"))
    broken_cm.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(_GET_SESSION, return_value=broken_cm),
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await verify_write(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "verify_write"


# ---------------------------------------------------------------------------
# Test 8 — missing bullhorn_write_result key (not in state at all)
# ---------------------------------------------------------------------------


async def test_verify_write_missing_key_treated_as_none() -> None:
    """If bullhorn_write_result is not present in state at all (key absent),
    verify_write must treat it as None and return an error dict."""
    from src.agent.nodes.verify_write import verify_write

    # State has NO bullhorn_write_result key.
    state: TimeAnomalyAlertState = {
        "alert_id": ALERT_ID,
        "tenant_id": TENANT_ID,
        "placement_id": PLACEMENT_ID,
        "period_end_date": date(2025, 4, 27),
        "alert_type": "A1",
        "severity": "MEDIUM",
        "alert_state": "DETECTED",
        "retry_count": 0,
        "confirm_intent_confirmed": True,
    }

    with (
        patch(_GET_SESSION) as mock_session,
        patch(_WRITE_AUDIT, new=AsyncMock()),
    ):
        result = await verify_write(state)

    assert "error_message" in result
    assert result["error_message"] is not None
    assert result["current_node"] == "verify_write"
    mock_session.assert_not_called()
