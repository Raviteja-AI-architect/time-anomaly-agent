"""Unit tests for src/agent/nodes/send_sms.py

Behaviour under test:
  - Reads state["outbound_sms_body"] and state["phone_number"]
  - Calls twilio_send_sms and creates an sms_conversations DB row
  - Generates a UUID sms_conversation_id, sets sms_outreach_sent_at to ISO datetime
  - Writes audit event with event_type='node.send_sms'
  - Returns {"sms_conversation_id": <str>, "sms_outreach_sent_at": <iso-str>,
             "current_node": "send_sms", "error_message": None}
  - None/empty outbound_sms_body → {"error_message": "No SMS body to send"}
  - Missing phone_number → {"error_message": ...}
  - Never raises

All external calls (Twilio SDK, DB session) are mocked — pure unit tests.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_NODE_MODULE = "src.agent.nodes.send_sms"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"
_TWILIO_PATH = f"{_NODE_MODULE}.twilio_send_sms"
_SESSION_PATH = f"{_NODE_MODULE}.get_tenant_session"

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()
_FAKE_MSG_SID = "SMfake123456"


def _base_state(
    outbound_body: str | None = "Please submit your timesheet.",
    phone_number: str | None = "+15551234567",
) -> dict:
    return {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "outbound_sms_body": outbound_body,
        "phone_number": phone_number,
        "current_node": "some_prior_node",
        "retry_count": 0,
    }


@asynccontextmanager
async def _mock_session(_tid):
    """Yield a mock async session for get_tenant_session patches."""
    sess = AsyncMock()
    result = MagicMock()
    result.fetchone.return_value = None
    sess.execute.return_value = result
    yield sess


# ---------------------------------------------------------------------------
# Test 1 — happy path returns sms_conversation_id
# ---------------------------------------------------------------------------


async def test_send_sms_returns_sms_conversation_id() -> None:
    """On a valid body, sms_conversation_id must be a non-empty string."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Please submit your timesheet.")
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock()),
    ):
        result = await send_sms(state)

    assert "sms_conversation_id" in result
    assert isinstance(result["sms_conversation_id"], str)
    assert len(result["sms_conversation_id"]) > 0


async def test_send_sms_conversation_id_is_valid_uuid() -> None:
    """sms_conversation_id must be parseable as a UUID."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Please submit your timesheet.")
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock()),
    ):
        result = await send_sms(state)

    parsed = uuid.UUID(result["sms_conversation_id"])
    assert parsed.version in (1, 4)


async def test_send_sms_each_call_produces_unique_conversation_id() -> None:
    """Two separate send_sms calls must produce distinct sms_conversation_id values."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Test body")
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock()),
    ):
        r1 = await send_sms(state)
        r2 = await send_sms(state)

    assert r1["sms_conversation_id"] != r2["sms_conversation_id"]


# ---------------------------------------------------------------------------
# Test 2 — sms_outreach_sent_at is a valid ISO datetime string
# ---------------------------------------------------------------------------


async def test_send_sms_returns_sms_outreach_sent_at() -> None:
    """sms_outreach_sent_at must be present and an ISO-formatted datetime string."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Please submit.")
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock()),
    ):
        result = await send_sms(state)

    assert "sms_outreach_sent_at" in result
    assert isinstance(result["sms_outreach_sent_at"], str)
    parsed = datetime.fromisoformat(result["sms_outreach_sent_at"])
    assert isinstance(parsed, datetime)


async def test_send_sms_sent_at_is_recent() -> None:
    """sms_outreach_sent_at must be close to now — it is set at call time."""
    from src.agent.nodes.send_sms import send_sms

    before = datetime.now(timezone.utc)
    state = _base_state("Please submit.")
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock()),
    ):
        result = await send_sms(state)
    after = datetime.now(timezone.utc)

    sent_at_raw = result["sms_outreach_sent_at"]
    sent_at = datetime.fromisoformat(sent_at_raw)
    if sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=timezone.utc)

    assert before <= sent_at <= after, (
        f"sms_outreach_sent_at={sent_at!r} not between {before!r} and {after!r}"
    )


# ---------------------------------------------------------------------------
# Test 3 — None / empty body returns error
# ---------------------------------------------------------------------------


async def test_send_sms_none_body_returns_error_message() -> None:
    """None outbound_sms_body must return error_message='No SMS body to send'."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state(None)
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_sms(state)

    assert result.get("error_message") == "No SMS body to send"


async def test_send_sms_empty_string_body_returns_error_message() -> None:
    """Empty string outbound_sms_body must also return error_message."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_sms(state)

    assert result.get("error_message") == "No SMS body to send"


async def test_send_sms_none_body_does_not_produce_conversation_id() -> None:
    """On None body error path, sms_conversation_id must not be set (or be None)."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state(None)
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await send_sms(state)

    assert not result.get("sms_conversation_id")


# ---------------------------------------------------------------------------
# Test 4 — audit event written
# ---------------------------------------------------------------------------


async def test_send_sms_writes_audit_event() -> None:
    """write_audit_event must be called exactly once on the happy path."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Submit your hours please.")
    audit_mock = AsyncMock()
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await send_sms(state)

    audit_mock.assert_called_once()


async def test_send_sms_audit_event_type_is_correct() -> None:
    """The audit event_type must be 'node.send_sms'."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Submit your hours please.")
    audit_mock = AsyncMock()
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await send_sms(state)

    _assert_audit_event_type(audit_mock, "node.send_sms")


# ---------------------------------------------------------------------------
# Test 5 — current_node and error_message on happy path
# ---------------------------------------------------------------------------


async def test_send_sms_sets_current_node() -> None:
    """current_node in returned dict must equal 'send_sms'."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Submit your hours please.")
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock()),
    ):
        result = await send_sms(state)

    assert result.get("current_node") == "send_sms"


async def test_send_sms_error_message_is_none_on_success() -> None:
    """error_message must be None (not absent, not a string) on success."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Submit your hours please.")
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock()),
    ):
        result = await send_sms(state)

    assert result.get("error_message") is None


# ---------------------------------------------------------------------------
# Test 6 — never raises
# ---------------------------------------------------------------------------


async def test_send_sms_never_raises_on_audit_failure() -> None:
    """Even if write_audit_event raises, send_sms must return an error dict."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state("Submit please.")
    with (
        patch(_TWILIO_PATH, AsyncMock(return_value=_FAKE_MSG_SID)),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock(side_effect=Exception("audit failure"))),
    ):
        result = await send_sms(state)

    assert isinstance(result, dict)


async def test_send_sms_missing_phone_number_returns_error() -> None:
    """Missing phone_number in state returns an error dict without calling Twilio."""
    from src.agent.nodes.send_sms import send_sms

    state = _base_state(phone_number=None)
    twilio_mock = AsyncMock()
    with (
        patch(_TWILIO_PATH, twilio_mock),
        patch(_SESSION_PATH, _mock_session),
        patch(_AUDIT_PATH, AsyncMock()),
    ):
        result = await send_sms(state)

    assert result.get("error_message") is not None
    twilio_mock.assert_not_awaited()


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
