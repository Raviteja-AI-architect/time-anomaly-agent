"""Unit tests for src/agent/nodes/run_detectors.py — run_detectors node.

Spec reference: CLAUDE.md hard rules #5 (audit event), #6 (idempotency), #2 (TDD).

The node must:
  - Open a tenant-scoped DB session via get_tenant_session(state["tenant_id"])
  - Fetch or default TimeAnomalyConfig from agent_settings
  - Construct DetectContext and call detect_a1, detect_a2, detect_c
  - Attempt detect_b but catch NotImplementedError silently (log INFO, return [])
  - For every AlertCandidate, issue INSERT OR IGNORE INTO agent_alerts
  - Call write_audit_event with event_type='node.run_detectors'
  - Return {"detected_alert_ids": [...], "current_node": "run_detectors", "error_message": None}
  - On any unhandled exception: return {"error_message": str(e), "current_node": "run_detectors"}
    without re-raising

All external collaborators are mocked — these are pure unit tests (no Postgres, no Twilio,
no Bullhorn).
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import date
from typing import Any
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

from src.agent.detectors.types import AlertCandidate, TimeAnomalyConfig
from src.agent.state import TimeAnomalyAlertState

# ---------------------------------------------------------------------------
# Module-level paths used in every patch() call.
# All patched at the *node* module's import namespace so the node's own
# references are replaced, not the originals in their home modules.
# ---------------------------------------------------------------------------

_NODE_MODULE = "src.agent.nodes.run_detectors"
_PATCH_GET_SESSION = f"{_NODE_MODULE}.get_tenant_session"
_PATCH_DETECT_A1 = f"{_NODE_MODULE}.detect_a1"
_PATCH_DETECT_A2 = f"{_NODE_MODULE}.detect_a2"
_PATCH_DETECT_B = f"{_NODE_MODULE}.detect_b"
_PATCH_DETECT_C = f"{_NODE_MODULE}.detect_c"
_PATCH_WRITE_AUDIT = f"{_NODE_MODULE}.write_audit_event"

# ---------------------------------------------------------------------------
# Canonical UUIDs for all tests
# ---------------------------------------------------------------------------

TENANT_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
PLACEMENT_ID = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
ALERT_ID = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
PERIOD_END = date(2025, 4, 27)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_state(
    *,
    tenant_id: uuid.UUID = TENANT_ID,
    placement_id: uuid.UUID = PLACEMENT_ID,
    period_end_date: date = PERIOD_END,
    alert_id: uuid.UUID = ALERT_ID,
) -> TimeAnomalyAlertState:
    """Return a minimal TimeAnomalyAlertState suitable for run_detectors."""
    return TimeAnomalyAlertState(
        alert_id=alert_id,
        tenant_id=tenant_id,
        placement_id=placement_id,
        period_end_date=period_end_date,
    )


def _make_session_mock() -> MagicMock:
    """Return a mock AsyncSession that accepts execute() calls silently."""
    session = MagicMock()
    session.execute = AsyncMock(return_value=None)
    session.commit = AsyncMock(return_value=None)
    return session


def _make_candidate(
    *,
    alert_type: str = "A1",
    severity: str = "MEDIUM",
    candidate_id: uuid.UUID | None = None,
) -> AlertCandidate:
    """Build a minimal AlertCandidate for use as detector return value."""
    return AlertCandidate(
        tenant_id=TENANT_ID,
        placement_id=PLACEMENT_ID,
        alert_type=alert_type,
        severity=severity,
        period_end_date=PERIOD_END,
        period_start_date=date(2025, 4, 20),
        trigger_context={"reason": "test", "period_end_date": str(PERIOD_END)},
    )


def _patch_session(session_mock: MagicMock):
    """Return a patch object for get_tenant_session that yields session_mock."""

    @asynccontextmanager
    async def _fake_session(_tenant_id: uuid.UUID):
        yield session_mock

    return patch(_PATCH_GET_SESSION, new=_fake_session)


# ---------------------------------------------------------------------------
# Test 1 — detect_a1, detect_a2, detect_c are all called; detect_b is attempted
#           but its NotImplementedError is caught and does not propagate.
# ---------------------------------------------------------------------------


async def test_run_detectors_calls_all_non_b_detectors() -> None:
    """The node must invoke detect_a1, detect_a2, and detect_c with the constructed
    DetectContext and placement_id. detect_b must also be attempted; its
    NotImplementedError must be silently swallowed — not re-raised, not surfaced
    in the returned dict's error_message."""
    from src.agent.nodes.run_detectors import run_detectors

    session_mock = _make_session_mock()
    detect_a1_mock = AsyncMock(return_value=[])
    detect_a2_mock = AsyncMock(return_value=[])
    detect_b_mock = AsyncMock(side_effect=NotImplementedError("detect_b not yet implemented"))
    detect_c_mock = AsyncMock(return_value=[])
    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state()

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=detect_a1_mock),
        patch(_PATCH_DETECT_A2, new=detect_a2_mock),
        patch(_PATCH_DETECT_B, new=detect_b_mock),
        patch(_PATCH_DETECT_C, new=detect_c_mock),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        result = await run_detectors(state)

    # All three real detectors must have been called.
    detect_a1_mock.assert_called_once()
    detect_a2_mock.assert_called_once()
    detect_c_mock.assert_called_once()
    # detect_b must have been attempted (called) even though it raises.
    detect_b_mock.assert_called_once()
    # The NotImplementedError must NOT surface as an error_message.
    assert result.get("error_message") is None, (
        f"NotImplementedError from detect_b must not surface in error_message, "
        f"got: {result.get('error_message')!r}"
    )


# ---------------------------------------------------------------------------
# Test 2 — detected_alert_ids contains the UUID strings for every new candidate
# ---------------------------------------------------------------------------


async def test_run_detectors_returns_detected_alert_ids() -> None:
    """When detectors return AlertCandidate objects the node must collect their
    persisted UUIDs and return them as strings in detected_alert_ids.

    The list must have one entry per unique candidate returned across all detectors.
    """
    from src.agent.nodes.run_detectors import run_detectors

    # Two candidates from two different detectors.
    candidate_a1 = _make_candidate(alert_type="A1")
    candidate_a2 = _make_candidate(alert_type="A2", severity="HIGH")

    # The session INSERT for each candidate must return a row with an id column
    # so the node can collect the new UUID.
    new_uuid_a1 = uuid.uuid4()
    new_uuid_a2 = uuid.uuid4()

    session_mock = _make_session_mock()

    # The node calls session.execute for each INSERT; we need the result to have
    # a scalar (the newly created alert id). We set up side_effect so calls
    # return UUIDs in order.
    insert_result_a1 = MagicMock()
    insert_result_a1.scalar_one.return_value = new_uuid_a1

    insert_result_a2 = MagicMock()
    insert_result_a2.scalar_one.return_value = new_uuid_a2

    session_mock.execute = AsyncMock(side_effect=[insert_result_a1, insert_result_a2])

    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state()

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=AsyncMock(return_value=[candidate_a1])),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[candidate_a2])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError)),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[])),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        result = await run_detectors(state)

    ids = result.get("detected_alert_ids")
    assert ids is not None, "run_detectors must return 'detected_alert_ids' key"
    assert isinstance(ids, list), f"detected_alert_ids must be a list, got {type(ids)}"
    assert len(ids) == 2, f"Expected 2 alert ids (one per candidate), got {len(ids)}: {ids}"
    # All entries must be strings.
    for entry in ids:
        assert isinstance(entry, str), (
            f"Every entry in detected_alert_ids must be a str UUID, got {type(entry)}: {entry!r}"
        )


# ---------------------------------------------------------------------------
# Test 3 — empty list when no detectors produce candidates
# ---------------------------------------------------------------------------


async def test_run_detectors_empty_when_no_candidates() -> None:
    """When all detectors return [] the node must return detected_alert_ids=[]
    and must NOT call session.execute for any INSERT (no rows to persist)."""
    from src.agent.nodes.run_detectors import run_detectors

    session_mock = _make_session_mock()
    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state()

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError)),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[])),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        result = await run_detectors(state)

    ids = result.get("detected_alert_ids")
    assert ids == [], (
        f"With no candidates detected_alert_ids must be [], got {ids!r}"
    )


# ---------------------------------------------------------------------------
# Test 4 — write_audit_event is called with event_type='node.run_detectors'
# ---------------------------------------------------------------------------


async def test_run_detectors_writes_audit_event() -> None:
    """The node must call write_audit_event exactly once with
    event_type='node.run_detectors'. This satisfies CLAUDE.md hard rule #5."""
    from src.agent.nodes.run_detectors import run_detectors

    session_mock = _make_session_mock()
    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state()

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError)),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[])),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        await run_detectors(state)

    assert write_audit_mock.call_count == 1, (
        f"write_audit_event must be called exactly once, got {write_audit_mock.call_count}"
    )

    # Extract the event_type from however it was passed (positional or keyword).
    call_args, call_kwargs = write_audit_mock.call_args
    all_args = list(call_args) + list(call_kwargs.values())
    kwarg_event_type = call_kwargs.get("event_type")

    if kwarg_event_type is not None:
        actual_event_type = kwarg_event_type
    else:
        # Positional: write_audit_event(session, tenant_id, alert_id, event_type, ...)
        # event_type is the 4th positional argument (index 3).
        assert len(call_args) >= 4, (
            f"write_audit_event called with too few positional args: {call_args}"
        )
        actual_event_type = call_args[3]

    assert actual_event_type == "node.run_detectors", (
        f"event_type must be 'node.run_detectors', got {actual_event_type!r}"
    )


# ---------------------------------------------------------------------------
# Test 5 — detect_b NotImplementedError is silently caught; node continues
# ---------------------------------------------------------------------------


async def test_run_detectors_handles_b_not_implemented() -> None:
    """detect_b always raises NotImplementedError.  The node must catch it
    and treat detector B as if it returned [] — execution must continue normally
    and the other detectors' results must still appear in detected_alert_ids."""
    from src.agent.nodes.run_detectors import run_detectors

    candidate_c = _make_candidate(alert_type="C_REG", severity="HIGH")

    new_uuid_c = uuid.uuid4()
    insert_result_c = MagicMock()
    insert_result_c.scalar_one.return_value = new_uuid_c

    session_mock = _make_session_mock()
    session_mock.execute = AsyncMock(return_value=insert_result_c)

    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state()

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError("not yet"))),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[candidate_c])),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        result = await run_detectors(state)

    # Node must not raise and must not surface an error_message.
    assert result.get("error_message") is None, (
        "detect_b NotImplementedError must not produce error_message in the returned dict"
    )
    # The C candidate must still have been processed.
    ids = result.get("detected_alert_ids", [])
    assert len(ids) == 1, (
        f"Candidate from detect_c must be included; expected 1 id, got {len(ids)}: {ids}"
    )


# ---------------------------------------------------------------------------
# Test 6 — unhandled exception returns error dict instead of raising
# ---------------------------------------------------------------------------


async def test_run_detectors_does_not_raise_on_exception() -> None:
    """If an unexpected exception occurs inside the node (e.g. session.execute
    raises an OperationalError) the node must NOT propagate the exception.
    Instead it must return a dict with 'error_message' set to str(e) and
    'current_node' set to 'run_detectors'.

    This keeps the LangGraph state machine from crashing — the router can
    inspect error_message and decide whether to retry or escalate."""
    from src.agent.nodes.run_detectors import run_detectors

    boom = RuntimeError("DB connection lost")

    session_mock = _make_session_mock()
    # Any call to session.execute will raise the DB error.
    session_mock.execute = AsyncMock(side_effect=boom)

    state = _make_state()

    with (
        _patch_session(session_mock),
        # detect_a1 returns a candidate so the node tries to INSERT.
        patch(_PATCH_DETECT_A1, new=AsyncMock(return_value=[_make_candidate()])),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError)),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[])),
        patch(_PATCH_WRITE_AUDIT, new=AsyncMock(return_value=None)),
    ):
        # Must not raise — any exception is swallowed and returned in the dict.
        result = await run_detectors(state)

    assert "error_message" in result, (
        "run_detectors must return 'error_message' key when an exception occurs"
    )
    assert result["error_message"] is not None, (
        "error_message must be non-None when an exception occurred"
    )
    assert "DB connection lost" in result["error_message"], (
        f"error_message must contain the original exception text; "
        f"got {result['error_message']!r}"
    )
    assert result.get("current_node") == "run_detectors", (
        "current_node must still be set to 'run_detectors' even on error"
    )


# ---------------------------------------------------------------------------
# Test 7 — current_node is always 'run_detectors' in the returned dict
# ---------------------------------------------------------------------------


async def test_run_detectors_sets_current_node() -> None:
    """The returned dict must always contain current_node='run_detectors'.
    This is true for both the happy path and the error path so that the
    LangGraph router always knows which node last executed."""
    from src.agent.nodes.run_detectors import run_detectors

    session_mock = _make_session_mock()
    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state()

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError)),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[])),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        result = await run_detectors(state)

    assert result.get("current_node") == "run_detectors", (
        f"current_node must be 'run_detectors', got {result.get('current_node')!r}"
    )


# ---------------------------------------------------------------------------
# Test 8 — session.execute is called with INSERT INTO agent_alerts per candidate
# ---------------------------------------------------------------------------


async def test_run_detectors_inserts_candidate_to_db() -> None:
    """For each AlertCandidate returned by any detector the node must call
    session.execute with a statement targeting 'agent_alerts'.

    The INSERT must use an idempotency strategy (ON CONFLICT DO NOTHING or
    equivalent) so that re-running the node on the same placement+period is
    safe — CLAUDE.md hard rule #6."""
    from src.agent.nodes.run_detectors import run_detectors

    candidate_a1 = _make_candidate(alert_type="A1")
    candidate_c = _make_candidate(alert_type="C_REG", severity="HIGH")

    new_uuid_a1 = uuid.uuid4()
    new_uuid_c = uuid.uuid4()

    def _make_insert_result(new_id: uuid.UUID) -> MagicMock:
        r = MagicMock()
        r.scalar_one.return_value = new_id
        return r

    session_mock = _make_session_mock()
    session_mock.execute = AsyncMock(
        side_effect=[
            _make_insert_result(new_uuid_a1),
            _make_insert_result(new_uuid_c),
        ]
    )

    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state()

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=AsyncMock(return_value=[candidate_a1])),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError)),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[candidate_c])),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        result = await run_detectors(state)

    # session.execute must have been called at least twice — once per candidate.
    assert session_mock.execute.call_count >= 2, (
        f"Expected at least 2 session.execute calls (one per candidate), "
        f"got {session_mock.execute.call_count}"
    )

    # Every call whose SQL text is available must reference agent_alerts.
    for i, single_call in enumerate(session_mock.execute.call_args_list):
        pos_args, _ = single_call
        if pos_args:
            sql_text = str(pos_args[0]).upper()
            if "INSERT" in sql_text:
                assert "AGENT_ALERTS" in sql_text, (
                    f"INSERT call #{i} does not target agent_alerts: {pos_args[0]!r}"
                )


# ---------------------------------------------------------------------------
# Test 9 — DetectContext is constructed with correct tenant_id and as_of_date
# ---------------------------------------------------------------------------


async def test_run_detectors_builds_detect_context_correctly() -> None:
    """The DetectContext passed to every detector must carry the tenant_id and
    as_of_date (= period_end_date) from the incoming state.

    We capture the argument passed to detect_a1 and inspect the context object."""
    from src.agent.nodes.run_detectors import run_detectors

    captured_ctx: list[Any] = []

    async def _capturing_a1(ctx: Any, placement_id: uuid.UUID) -> list:
        captured_ctx.append(ctx)
        return []

    session_mock = _make_session_mock()
    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state(tenant_id=TENANT_ID, period_end_date=PERIOD_END)

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=_capturing_a1),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError)),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[])),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        await run_detectors(state)

    assert len(captured_ctx) == 1, "detect_a1 must have been called exactly once"
    ctx = captured_ctx[0]

    assert ctx.tenant_id == TENANT_ID, (
        f"DetectContext.tenant_id must equal state['tenant_id'], got {ctx.tenant_id!r}"
    )
    assert ctx.as_of_date == PERIOD_END, (
        f"DetectContext.as_of_date must equal state['period_end_date'], got {ctx.as_of_date!r}"
    )


# ---------------------------------------------------------------------------
# Test 10 — error_message is None in the happy-path return value
# ---------------------------------------------------------------------------


async def test_run_detectors_error_message_none_on_success() -> None:
    """When no unexpected exception occurs the returned dict must contain
    error_message=None (not a missing key, but explicitly None) so downstream
    conditional edges can compare without a KeyError."""
    from src.agent.nodes.run_detectors import run_detectors

    session_mock = _make_session_mock()
    write_audit_mock = AsyncMock(return_value=None)

    state = _make_state()

    with (
        _patch_session(session_mock),
        patch(_PATCH_DETECT_A1, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_A2, new=AsyncMock(return_value=[])),
        patch(_PATCH_DETECT_B, new=AsyncMock(side_effect=NotImplementedError)),
        patch(_PATCH_DETECT_C, new=AsyncMock(return_value=[])),
        patch(_PATCH_WRITE_AUDIT, new=write_audit_mock),
    ):
        result = await run_detectors(state)

    assert "error_message" in result, (
        "error_message key must always be present in the returned dict"
    )
    assert result["error_message"] is None, (
        f"error_message must be None on the happy path, got {result['error_message']!r}"
    )
