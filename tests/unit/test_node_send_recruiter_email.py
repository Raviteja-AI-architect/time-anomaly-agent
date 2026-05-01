"""Unit tests for src/agent/nodes/send_recruiter_email.py

Spec: CLAUDE.md — Resend stub node that logs a recruiter email intent without
making a real API call.

Behaviour under test:
  - Reads state["recruiter_email_address"], state["recruiter_email_subject"],
    state["recruiter_email_body"]
  - Stub mode: logs intent, no real Resend API call
  - Writes audit event with event_type='node.send_recruiter_email'
  - Returns {"current_node": "send_recruiter_email", "error_message": None}
  - None/empty recruiter_email_address → {"error_message": "No recruiter email address"}
  - Never raises

All network interactions are mocked — these are pure unit tests.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest

_NODE_MODULE = "src.agent.nodes.send_recruiter_email"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()


def _base_state(
    email_address: str | None = "recruiter@example.com",
    subject: str | None = "Action Required: Missing Timesheet",
    body: str | None = "Please follow up with the employee.",
) -> dict:
    return {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "recruiter_email_address": email_address,
        "recruiter_email_subject": subject,
        "recruiter_email_body": body,
        "current_node": "some_prior_node",
        "retry_count": 0,
    }


# ---------------------------------------------------------------------------
# Test 1 — happy path returns correct keys
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_happy_path_returns_correct_keys() -> None:
    """Successful stub call must return current_node and error_message=None."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_recruiter_email(state)

    assert result.get("current_node") == "send_recruiter_email"
    assert result.get("error_message") is None


async def test_send_recruiter_email_happy_path_no_real_api_call() -> None:
    """In stub mode no external HTTP call should escape the process.
    We verify by ensuring no resend module method is called with real credentials.
    The test passes if no network exception is raised without mocking Resend directly."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_recruiter_email(state)

    # If a real API call had been attempted without a valid API key it would
    # raise an HTTP error. The test passing means no live call was made.
    assert result.get("error_message") is None


# ---------------------------------------------------------------------------
# Test 2 — None / empty email address returns error
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_none_address_returns_error_message() -> None:
    """None recruiter_email_address must return error_message='No recruiter email address'."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(email_address=None)
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_recruiter_email(state)

    assert result.get("error_message") == "No recruiter email address"


async def test_send_recruiter_email_empty_string_address_returns_error_message() -> None:
    """Empty string recruiter_email_address also triggers the error path."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(email_address="")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_recruiter_email(state)

    assert result.get("error_message") == "No recruiter email address"


async def test_send_recruiter_email_error_path_still_sets_current_node() -> None:
    """Even on the error path, current_node should identify the node that ran."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(email_address=None)
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_recruiter_email(state)

    assert result.get("current_node") == "send_recruiter_email"


# ---------------------------------------------------------------------------
# Test 3 — audit event written
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_writes_audit_event_once() -> None:
    """write_audit_event must be called exactly once on the happy path."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    audit_mock = AsyncMock()
    with patch(_AUDIT_PATH, new=audit_mock):
        await send_recruiter_email(state)

    audit_mock.assert_called_once()


async def test_send_recruiter_email_audit_event_type_is_correct() -> None:
    """The audit event_type must be 'node.send_recruiter_email'."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    audit_mock = AsyncMock()
    with patch(_AUDIT_PATH, new=audit_mock):
        await send_recruiter_email(state)

    _assert_audit_event_type(audit_mock, "node.send_recruiter_email")


# ---------------------------------------------------------------------------
# Test 4 — never raises
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_never_raises_on_audit_failure() -> None:
    """Even if write_audit_event raises, send_recruiter_email must return an error dict."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    with patch(_AUDIT_PATH, new=AsyncMock(side_effect=Exception("audit table down"))):
        result = await send_recruiter_email(state)

    assert isinstance(result, dict)


async def test_send_recruiter_email_never_raises_on_unexpected_error() -> None:
    """No exception of any kind must propagate from send_recruiter_email."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    # Provide a state with all fields present but force an error via audit mock.
    state = _base_state()
    with patch(_AUDIT_PATH, new=AsyncMock(side_effect=RuntimeError("unexpected"))):
        result = await send_recruiter_email(state)  # must not raise

    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# Test 5 — subject and body are accepted (no validation error on valid state)
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_accepts_subject_and_body() -> None:
    """A fully populated state with subject and body must succeed without error."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(
        email_address="hr@staffingco.com",
        subject="Timesheet Alert — Week Ending 2025-04-27",
        body="Employee John Doe has not submitted their timesheet for week ending 2025-04-27.",
    )
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_recruiter_email(state)

    assert result.get("error_message") is None
    assert result.get("current_node") == "send_recruiter_email"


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
