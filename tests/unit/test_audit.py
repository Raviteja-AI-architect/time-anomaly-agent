"""Unit tests for src/agent/audit.py — write_audit_event helper.

Spec reference: CLAUDE.md hard rule #5
  "Every graph node writes an agent_alert_events row before returning."

The helper must:
  - Issue exactly one INSERT INTO agent_alert_events via session.execute(text(...), params)
  - Serialise tenant_id and alert_id as strings (UUID → str) in the bind params
  - Default actor_type to 'agent' and actor_id to 'time_anomaly'
  - Default reversal_available to False
  - Pass metadata through as-is (dict or None)
  - Pass prior_state_snapshot through as-is (dict or None)
  - Never call session.commit() — commit is the caller's responsibility
  - Be a proper async coroutine

All DB interaction is mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import inspect
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, call

import pytest

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

TENANT_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
ALERT_ID = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")


def _make_session() -> MagicMock:
    """Return a mock AsyncSession whose execute is an AsyncMock returning None."""
    session = MagicMock()
    session.execute = AsyncMock(return_value=None)
    session.commit = AsyncMock(return_value=None)
    return session


def _get_bound_params(session: MagicMock) -> dict[str, Any]:
    """Extract the bind-parameter dict from the first session.execute call."""
    assert session.execute.call_count >= 1, "session.execute was never called"
    pos_args, kw_args = session.execute.call_args
    # session.execute(text_clause, params_dict)
    # params may be the second positional arg or a kwarg named 'params'
    if len(pos_args) >= 2:
        return pos_args[1]
    return kw_args.get("params", kw_args)


def _get_sql_text(session: MagicMock) -> str:
    """Extract the SQL string from the first session.execute call."""
    pos_args, _ = session.execute.call_args
    # The first positional argument should be a SQLAlchemy text() construct.
    # Coerce to string to avoid coupling tests to TextClause internals.
    return str(pos_args[0])


# ---------------------------------------------------------------------------
# Test 1 — session.execute is called exactly once with an INSERT statement
# ---------------------------------------------------------------------------


async def test_write_audit_event_inserts_row() -> None:
    """session.execute must be called exactly once and the SQL must be an INSERT
    into agent_alert_events."""
    from src.agent.audit import write_audit_event

    session = _make_session()

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.run_detectors",
    )

    assert session.execute.call_count == 1, (
        f"Expected exactly 1 call to session.execute, got {session.execute.call_count}"
    )

    sql = _get_sql_text(session)
    assert "INSERT" in sql.upper(), f"SQL does not contain INSERT: {sql!r}"
    assert "agent_alert_events" in sql, (
        f"SQL does not target agent_alert_events: {sql!r}"
    )


# ---------------------------------------------------------------------------
# Test 2 — tenant_id and alert_id are serialised as strings
# ---------------------------------------------------------------------------


async def test_write_audit_event_uses_correct_tenant_and_alert_ids() -> None:
    """tenant_id and alert_id must appear in the bind params as str, not UUID objects.
    PostgreSQL text() bindings require plain Python types; UUID objects would need
    explicit cast and the helper must handle that conversion internally."""
    from src.agent.audit import write_audit_event

    session = _make_session()

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.run_detectors",
    )

    params = _get_bound_params(session)

    assert "tenant_id" in params, f"'tenant_id' missing from bind params: {params}"
    assert "alert_id" in params, f"'alert_id' missing from bind params: {params}"

    assert params["tenant_id"] == str(TENANT_ID), (
        f"tenant_id not serialised as str: {params['tenant_id']!r}"
    )
    assert params["alert_id"] == str(ALERT_ID), (
        f"alert_id not serialised as str: {params['alert_id']!r}"
    )


# ---------------------------------------------------------------------------
# Test 3 — actor_type defaults to 'agent'
# ---------------------------------------------------------------------------


async def test_write_audit_event_defaults_actor_type_agent() -> None:
    """When actor_type is not passed, the bind params must contain actor_type='agent'."""
    from src.agent.audit import write_audit_event

    session = _make_session()

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.outreach",
    )

    params = _get_bound_params(session)

    assert "actor_type" in params, f"'actor_type' missing from bind params: {params}"
    assert params["actor_type"] == "agent", (
        f"actor_type defaulted to {params['actor_type']!r}, expected 'agent'"
    )


# ---------------------------------------------------------------------------
# Test 4 — reversal_available defaults to False
# ---------------------------------------------------------------------------


async def test_write_audit_event_defaults_reversal_false() -> None:
    """When reversal_available is omitted, it must be False in the bind params."""
    from src.agent.audit import write_audit_event

    session = _make_session()

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.wait_for_reply",
    )

    params = _get_bound_params(session)

    assert "reversal_available" in params, (
        f"'reversal_available' missing from bind params: {params}"
    )
    assert params["reversal_available"] is False, (
        f"reversal_available defaulted to {params['reversal_available']!r}, expected False"
    )


# ---------------------------------------------------------------------------
# Test 5 — metadata dict is passed through as-is
# ---------------------------------------------------------------------------


async def test_write_audit_event_passes_metadata() -> None:
    """A metadata dict provided by the caller must appear verbatim in the bind params."""
    from src.agent.audit import write_audit_event

    session = _make_session()
    meta = {"sweep_id": "abc-123", "placement_count": 42}

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.run_detectors",
        metadata=meta,
    )

    params = _get_bound_params(session)

    import json as _json
    assert "metadata" in params, f"'metadata' missing from bind params: {params}"
    assert params["metadata"] == _json.dumps(meta), (
        f"metadata not serialized correctly: expected {_json.dumps(meta)!r}, got {params['metadata']!r}"
    )


# ---------------------------------------------------------------------------
# Test 6 — None metadata is serialised as None (not omitted or converted)
# ---------------------------------------------------------------------------


async def test_write_audit_event_none_metadata_is_null() -> None:
    """When metadata=None (the default), the bind params must carry None, not a missing key."""
    from src.agent.audit import write_audit_event

    session = _make_session()

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.escalate",
        metadata=None,
    )

    params = _get_bound_params(session)

    assert "metadata" in params, (
        f"'metadata' key must be present even when value is None: {params}"
    )
    assert params["metadata"] is None, (
        f"None metadata must be passed as None, got {params['metadata']!r}"
    )


# ---------------------------------------------------------------------------
# Test 7 — reversal_available=True is passed through
# ---------------------------------------------------------------------------


async def test_write_audit_event_reversal_true() -> None:
    """When the caller passes reversal_available=True it must reach the bind params."""
    from src.agent.audit import write_audit_event

    session = _make_session()

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.bh1_write",
        reversal_available=True,
    )

    params = _get_bound_params(session)

    assert params.get("reversal_available") is True, (
        f"reversal_available=True not reflected in params: {params}"
    )


# ---------------------------------------------------------------------------
# Test 8 — prior_state_snapshot dict is passed through as-is
# ---------------------------------------------------------------------------


async def test_write_audit_event_prior_state_snapshot() -> None:
    """A prior_state_snapshot dict must appear verbatim in the bind params."""
    from src.agent.audit import write_audit_event

    session = _make_session()
    snapshot = {"alert_state": "detected", "placement_status": "Active"}

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.bh1_write",
        reversal_available=True,
        prior_state_snapshot=snapshot,
    )

    params = _get_bound_params(session)

    assert "prior_state_snapshot" in params, (
        f"'prior_state_snapshot' missing from bind params: {params}"
    )
    import json as _json
    assert params["prior_state_snapshot"] == _json.dumps(snapshot), (
        f"prior_state_snapshot not serialized correctly: "
        f"expected {_json.dumps(snapshot)!r}, got {params['prior_state_snapshot']!r}"
    )


# ---------------------------------------------------------------------------
# Test 9 — function is a coroutine (async def)
# ---------------------------------------------------------------------------


def test_write_audit_event_is_async() -> None:
    """write_audit_event must be an async function so nodes can await it."""
    from src.agent.audit import write_audit_event

    assert inspect.iscoroutinefunction(write_audit_event), (
        "write_audit_event must be declared as 'async def', not a regular function"
    )


# ---------------------------------------------------------------------------
# Test 10 — function does NOT call session.commit()
# ---------------------------------------------------------------------------


async def test_write_audit_event_does_not_commit() -> None:
    """Committing the transaction is the caller's (node's) responsibility.
    write_audit_event must never call session.commit() — doing so would
    prematurely close the transaction and prevent the node from rolling back
    on error."""
    from src.agent.audit import write_audit_event

    session = _make_session()

    await write_audit_event(
        session=session,
        tenant_id=TENANT_ID,
        alert_id=ALERT_ID,
        event_type="node.run_detectors",
    )

    session.commit.assert_not_called()
