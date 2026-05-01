"""Unit tests for src/agent/nodes/add_placement_note.py

Spec: CLAUDE.md — every Bullhorn write node must:
  1. Check confirm_intent_confirmed == True before making any BH call.
  2. Guard: if placement_note_text is None or empty string, return error dict immediately.
  3. Set bullhorn_write_result in the return dict so verify_write can inspect it.
  4. Write one audit event with event_type='node.add_placement_note'.
  5. Never raise — errors return an error dict.
  6. Return {"bullhorn_write_result": ..., "alert_state": "AGENT_PROCESSING",
             "current_node": "add_placement_note", "error_message": None} on success.

All DB interactions are mocked — pure unit tests (no Postgres, no real BH).
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

_NODE_MODULE = "src.agent.nodes.add_placement_note"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"
_SESSION_PATH = f"{_NODE_MODULE}.get_tenant_session"

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()
_PLACEMENT_ID = uuid.uuid4()
_NOTE_TEXT = "Timesheet anomaly detected — missing submission for week ending 2026-04-25."


def _base_state(
    *,
    confirmed: bool = True,
    note_text: str | None = _NOTE_TEXT,
) -> dict:
    state: dict = {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "placement_id": _PLACEMENT_ID,
        "confirm_intent_confirmed": confirmed,
        "current_node": "confirm_intent",
    }
    if note_text is not None:
        state["placement_note_text"] = note_text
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


async def test_add_placement_note_sets_bullhorn_write_result_on_success() -> None:
    """Successful call must return bullhorn_write_result — required by verify_write."""
    from src.agent.nodes.add_placement_note import add_placement_note

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, note_text=_NOTE_TEXT)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await add_placement_note(state)

    assert "bullhorn_write_result" in result, (
        "add_placement_note must set bullhorn_write_result for verify_write"
    )
    assert result["bullhorn_write_result"] is not None


# ---------------------------------------------------------------------------
# Test 2 — placement_note_text is None: return error, no BH call
# ---------------------------------------------------------------------------


async def test_add_placement_note_none_note_text_returns_error() -> None:
    """If placement_note_text is absent/None, node must return error dict
    and must NOT make a BH call."""
    from src.agent.nodes.add_placement_note import add_placement_note

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, note_text=None)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await add_placement_note(state)

    assert result.get("error_message") is not None, (
        "Expected error_message when placement_note_text is None"
    )
    assert result.get("bullhorn_write_result") is None or result.get("bullhorn_write_result") == {}


# ---------------------------------------------------------------------------
# Test 3 — placement_note_text is empty string: return error, no BH call
# ---------------------------------------------------------------------------


async def test_add_placement_note_empty_note_text_returns_error() -> None:
    """An empty string for placement_note_text is functionally equivalent to None
    — must return an error dict without calling BH."""
    from src.agent.nodes.add_placement_note import add_placement_note

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, note_text="")

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await add_placement_note(state)

    assert result.get("error_message") is not None, (
        "Expected error_message when placement_note_text is empty string"
    )
    assert result.get("bullhorn_write_result") is None or result.get("bullhorn_write_result") == {}


# ---------------------------------------------------------------------------
# Test 4 — confirm_intent_confirmed=False: return error, no BH call
# ---------------------------------------------------------------------------


async def test_add_placement_note_requires_confirm_intent() -> None:
    """If confirm_intent_confirmed is not True, node must return an error dict."""
    from src.agent.nodes.add_placement_note import add_placement_note

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=False, note_text=_NOTE_TEXT)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await add_placement_note(state)

    assert result.get("error_message") is not None
    assert "confirm_intent" in result["error_message"].lower(), (
        f"error_message should mention confirm_intent: {result['error_message']!r}"
    )
    assert result.get("bullhorn_write_result") is None or result.get("bullhorn_write_result") == {}


# ---------------------------------------------------------------------------
# Test 5 — audit event written with correct event_type
# ---------------------------------------------------------------------------


async def test_add_placement_note_writes_audit_event_with_correct_type() -> None:
    """write_audit_event must be called once with event_type='node.add_placement_note'."""
    from src.agent.nodes.add_placement_note import add_placement_note

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, note_text=_NOTE_TEXT)
    audit_mock = AsyncMock()

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await add_placement_note(state)

    audit_mock.assert_called_once()
    _assert_audit_event_type(audit_mock, "node.add_placement_note")


# ---------------------------------------------------------------------------
# Test 6 — exception returns error dict, never raises
# ---------------------------------------------------------------------------


async def test_add_placement_note_db_exception_returns_error_dict() -> None:
    """A DB/BH exception must be caught and returned as error_message — never raised."""
    from src.agent.nodes.add_placement_note import add_placement_note

    error_session = _make_mock_session()
    error_session.execute.side_effect = RuntimeError("serialisation failure")
    ctx, _ = _make_session_ctx(error_session)
    state = _base_state(confirmed=True, note_text=_NOTE_TEXT)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await add_placement_note(state)

    assert result.get("error_message") is not None
    assert "serialisation failure" in result["error_message"]


# ---------------------------------------------------------------------------
# Test 7 — node never raises under any circumstance
# ---------------------------------------------------------------------------


async def test_add_placement_note_never_raises() -> None:
    """add_placement_note must never raise — always returns a dict."""
    from src.agent.nodes.add_placement_note import add_placement_note

    error_session = _make_mock_session()
    error_session.execute.side_effect = Exception("catastrophic failure")
    ctx, _ = _make_session_ctx(error_session)
    state = _base_state(confirmed=True, note_text=_NOTE_TEXT)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await add_placement_note(state)

    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# Test 8 — successful return dict has all required keys
# ---------------------------------------------------------------------------


async def test_add_placement_note_success_return_dict_keys() -> None:
    """Successful result must include alert_state, current_node, error_message=None."""
    from src.agent.nodes.add_placement_note import add_placement_note

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, note_text=_NOTE_TEXT)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await add_placement_note(state)

    assert result["current_node"] == "add_placement_note"
    assert result["error_message"] is None
    assert result.get("alert_state") == "AGENT_PROCESSING"


# ---------------------------------------------------------------------------
# Test 9 — bullhorn_write_result contains changedEntityId
# ---------------------------------------------------------------------------


async def test_add_placement_note_write_result_has_changed_entity_id() -> None:
    """bullhorn_write_result must contain 'changedEntityId' matching the placement_id."""
    from src.agent.nodes.add_placement_note import add_placement_note

    ctx, _session = _make_session_ctx()
    state = _base_state(confirmed=True, note_text=_NOTE_TEXT)

    with (
        patch(_SESSION_PATH, new=ctx),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await add_placement_note(state)

    bh_result = result["bullhorn_write_result"]
    assert "changedEntityId" in bh_result, (
        f"bullhorn_write_result missing 'changedEntityId': {bh_result!r}"
    )
    assert bh_result["changedEntityId"] == str(_PLACEMENT_ID)


# ---------------------------------------------------------------------------
# Test 10 — RLS: get_tenant_session called with correct tenant_id
# ---------------------------------------------------------------------------


async def test_add_placement_note_opens_session_with_correct_tenant_id() -> None:
    """get_tenant_session must be invoked with state['tenant_id'] to enforce RLS."""
    from src.agent.nodes.add_placement_note import add_placement_note

    tenant_id = uuid.uuid4()
    state = _base_state(confirmed=True, note_text=_NOTE_TEXT)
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
        await add_placement_note(state)

    assert len(captured) >= 1
    assert captured[0] == tenant_id
