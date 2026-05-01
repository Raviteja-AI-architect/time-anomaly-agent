"""Unit tests for src/agent/nodes/update_placement_status.py

Spec: CLAUDE.md — every Bullhorn write node must:
  1. Check confirm_intent_confirmed == True before making any BH call.
  2. Guard: if new_placement_status is None, return error dict immediately.
  3. Set bullhorn_write_result in the return dict so verify_write can inspect it.
  4. Write one audit event with event_type='node.update_placement_status'.
  5. Never raise — errors return an error dict.
  6. Return {"bullhorn_write_result": ..., "alert_state": "AGENT_PROCESSING",
             "current_node": "update_placement_status", "error_message": None} on success.

All DB interactions are mocked — pure unit tests (no Postgres, no real BH).
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

_NODE_MODULE = "src.agent.nodes.update_placement_status"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"
_SESSION_PATH = f"{_NODE_MODULE}.get_tenant_session"

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()
_PLACEMENT_ID = uuid.uuid4()
_PLACEMENT_STATUS = "Terminated"


def _base_state(
    *,
    confirmed: bool = True,
    status: str | None = _PLACEMENT_STATUS,
) -> dict:
    state: dict = {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "placement_id": _PLACEMENT_ID,
        "confirm_intent_confirmed": confirmed,
        "current_node": "confirm_intent",
    }
    if status is not None:
        state["new_placement_status"] = status
    return state


def _make_mock_session() -> MagicMock:
    session = MagicMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    return session


def _make_session_ctx(session: MagicMock | None = None):
    _session = session or _make_mock_session()

    @asynccontextmanager
    async def _ctx(_tenant_id):
        yield _session

    return _ctx, _session


def _assert_audit_event_type(mock: AsyncMock, expected_type: str) -> None:
    assert mock.called, "write_audit_event was not called"
    args, kwargs = mock.call_args
    event_type_value = kwargs.get("event_type") or (args[2] if len(args) > 2 else None)
    assert event_type_value == expected_type, (
        f"Expected event_type={expected_type!r}, got {event_type_value!r}"
    )


# ---------------------------------------------------------------------------
# Test 1 — happy path: bullhorn_write_result is set
# ---------------------------------------------------------------------------


async def test_update_placement_status_sets_bullhorn_write_result_on_success() -> None:
    """Successful call must return bullhorn_write_result — required by verify_write."""
    from src.agent.nodes.update_placement_status import update_placement_status

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, status=_PLACEMENT_STATUS)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await update_placement_status(state)

    assert "bullhorn_write_result" in result, (
        "update_placement_status must set bullhorn_write_result for verify_write"
    )
    assert result["bullhorn_write_result"] is not None


# ---------------------------------------------------------------------------
# Test 2 — new_placement_status is None: return error, no BH call
# ---------------------------------------------------------------------------


async def test_update_placement_status_none_status_returns_error() -> None:
    """If new_placement_status is absent/None, node must return error dict
    and must NOT make a BH call."""
    from src.agent.nodes.update_placement_status import update_placement_status

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, status=None)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await update_placement_status(state)

    assert result.get("error_message") is not None, (
        "Expected error_message when new_placement_status is None"
    )
    assert result.get("bullhorn_write_result") is None or result.get("bullhorn_write_result") == {}


# ---------------------------------------------------------------------------
# Test 3 — confirm_intent_confirmed=False: return error, no BH call
# ---------------------------------------------------------------------------


async def test_update_placement_status_requires_confirm_intent() -> None:
    """If confirm_intent_confirmed is not True, node must return an error dict."""
    from src.agent.nodes.update_placement_status import update_placement_status

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=False, status=_PLACEMENT_STATUS)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await update_placement_status(state)

    assert result.get("error_message") is not None
    assert "confirm_intent" in result["error_message"].lower(), (
        f"error_message should mention confirm_intent: {result['error_message']!r}"
    )
    assert result.get("bullhorn_write_result") is None or result.get("bullhorn_write_result") == {}


# ---------------------------------------------------------------------------
# Test 4 — audit event written with correct event_type
# ---------------------------------------------------------------------------


async def test_update_placement_status_writes_audit_event_with_correct_type() -> None:
    """write_audit_event must be called once with event_type='node.update_placement_status'."""
    from src.agent.nodes.update_placement_status import update_placement_status

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, status=_PLACEMENT_STATUS)
    audit_mock = AsyncMock()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await update_placement_status(state)

    audit_mock.assert_called_once()
    _assert_audit_event_type(audit_mock, "node.update_placement_status")


# ---------------------------------------------------------------------------
# Test 5 — exception returns error dict, never raises
# ---------------------------------------------------------------------------


async def test_update_placement_status_db_exception_returns_error_dict() -> None:
    """A DB/BH exception must be caught and returned as error_message — never raised."""
    from src.agent.nodes.update_placement_status import update_placement_status

    error_session = _make_mock_session()
    error_session.execute.side_effect = RuntimeError("deadlock detected")
    ctx, _ = _make_session_ctx(error_session)
    state = _base_state(confirmed=True, status=_PLACEMENT_STATUS)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await update_placement_status(state)

    assert result.get("error_message") is not None
    assert "deadlock detected" in result["error_message"]


# ---------------------------------------------------------------------------
# Test 6 — node never raises under any circumstance
# ---------------------------------------------------------------------------


async def test_update_placement_status_never_raises() -> None:
    """update_placement_status must never raise — always returns a dict."""
    from src.agent.nodes.update_placement_status import update_placement_status

    error_session = _make_mock_session()
    error_session.execute.side_effect = Exception("unexpected error")
    ctx, _ = _make_session_ctx(error_session)
    state = _base_state(confirmed=True, status=_PLACEMENT_STATUS)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await update_placement_status(state)

    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# Test 7 — successful return dict has all required keys
# ---------------------------------------------------------------------------


async def test_update_placement_status_success_return_dict_keys() -> None:
    """Successful result must include alert_state, current_node, error_message=None."""
    from src.agent.nodes.update_placement_status import update_placement_status

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, status=_PLACEMENT_STATUS)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await update_placement_status(state)

    assert result["current_node"] == "update_placement_status"
    assert result["error_message"] is None
    assert result.get("alert_state") == "AGENT_PROCESSING"


# ---------------------------------------------------------------------------
# Test 8 — bullhorn_write_result contains changedEntityId
# ---------------------------------------------------------------------------


async def test_update_placement_status_write_result_has_changed_entity_id() -> None:
    """bullhorn_write_result must contain 'changedEntityId' matching the placement_id."""
    from src.agent.nodes.update_placement_status import update_placement_status

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, status=_PLACEMENT_STATUS)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await update_placement_status(state)

    bh_result = result["bullhorn_write_result"]
    assert "changedEntityId" in bh_result, (
        f"bullhorn_write_result missing 'changedEntityId': {bh_result!r}"
    )
    assert bh_result["changedEntityId"] == str(_PLACEMENT_ID)


# ---------------------------------------------------------------------------
# Test 9 — RLS: get_tenant_session called with correct tenant_id
# ---------------------------------------------------------------------------


async def test_update_placement_status_opens_session_with_correct_tenant_id() -> None:
    """get_tenant_session must be invoked with state['tenant_id'] to enforce RLS."""
    from src.agent.nodes.update_placement_status import update_placement_status

    tenant_id = uuid.uuid4()
    state = _base_state(confirmed=True, status=_PLACEMENT_STATUS)
    state["tenant_id"] = tenant_id
    captured: list = []

    @asynccontextmanager
    async def _recording_ctx(_tid):
        captured.append(_tid)
        yield _make_mock_session()

    with (
        patch(_SESSION_PATH, new=_recording_ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        await update_placement_status(state)

    assert len(captured) >= 1
    assert captured[0] == tenant_id
