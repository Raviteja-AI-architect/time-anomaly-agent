"""Unit tests for src/agent/nodes/send_recruiter_email.py (Phase 7).

Behaviour under test:
  - Reads recruiter_email_address from state; error if absent/empty
  - Calls render_by_key (mocked) then send_email (mocked)
  - Writes one audit event via write_audit_event
  - Returns {current_node: "send_recruiter_email", error_message: None}
  - Never raises

All external calls (DB, Resend, templates) are mocked — pure unit tests.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_NODE_MODULE = "src.agent.nodes.send_recruiter_email"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"
_SEND_EMAIL_PATH = f"{_NODE_MODULE}.send_email"
_RENDER_PATH = f"{_NODE_MODULE}.render_by_key"
_SESSION_PATH = f"{_NODE_MODULE}.get_tenant_session"

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()
_PLACEMENT_ID = uuid.uuid4()


def _base_state(
    email_address: str | None = "recruiter@example.com",
    alert_type: str = "A2",
    template_key: str | None = None,
) -> dict:
    return {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "placement_id": _PLACEMENT_ID,
        "period_end_date": date(2025, 3, 7),
        "recruiter_email_address": email_address,
        "alert_type": alert_type,
        "recruiter_email_template_key": template_key,
        "current_node": "some_prior_node",
        "retry_count": 0,
    }


def _fake_rendered_email():
    from src.email.templates import RenderedEmail  # noqa: PLC0415
    return RenderedEmail(subject="Test Subject", body_html="<p>Test</p>", body_text="Test")


@asynccontextmanager
async def _null_session(_tid):
    mock_sess = AsyncMock()
    # placement query returns a row with candidate_name and client_name.
    # execute must return a plain MagicMock so .fetchone() is synchronous;
    # if return_value is AsyncMock, .fetchone() yields a coroutine not a row.
    row = MagicMock()
    row.candidate_name = "Alice Smith"
    row.client_name = "Acme Corp"
    execute_result = MagicMock()
    execute_result.fetchone.return_value = row
    mock_sess.execute = AsyncMock(return_value=execute_result)
    yield mock_sess


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_returns_correct_keys() -> None:
    """Success path returns current_node and error_message=None."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL_PATH, new=AsyncMock(return_value="re-msg-123")),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await send_recruiter_email(state)

    assert result.get("current_node") == "send_recruiter_email"
    assert result.get("error_message") is None


async def test_send_recruiter_email_calls_send_email_once() -> None:
    """send_email must be called exactly once on the happy path."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    send_mock = AsyncMock(return_value="re-msg-123")
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL_PATH, new=send_mock),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        await send_recruiter_email(state)

    send_mock.assert_called_once()


async def test_send_recruiter_email_passes_email_address_to_send() -> None:
    """send_email is called with the recruiter_email_address from state."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(email_address="hr@staffingco.com")
    send_mock = AsyncMock(return_value="re-msg-123")
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL_PATH, new=send_mock),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        await send_recruiter_email(state)

    call_args = send_mock.call_args
    assert call_args.args[1] == "hr@staffingco.com"


async def test_send_recruiter_email_writes_audit_event_once() -> None:
    """write_audit_event is called exactly once."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    audit_mock = AsyncMock()
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL_PATH, new=AsyncMock(return_value="re-msg-123")),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await send_recruiter_email(state)

    audit_mock.assert_called_once()


async def test_send_recruiter_email_audit_event_type() -> None:
    """Audit event_type must be 'node.send_recruiter_email'."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    audit_mock = AsyncMock()
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL_PATH, new=AsyncMock(return_value="re-msg-123")),
        patch(_AUDIT_PATH, new=audit_mock),
    ):
        await send_recruiter_email(state)

    _, kwargs = audit_mock.call_args
    assert kwargs.get("event_type") == "node.send_recruiter_email"


# ---------------------------------------------------------------------------
# Missing email address
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_none_address_returns_error() -> None:
    """None recruiter_email_address returns error_message='No recruiter email address'."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(email_address=None)
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL_PATH, new=AsyncMock()),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await send_recruiter_email(state)

    assert result.get("error_message") == "No recruiter email address"
    assert result.get("current_node") == "send_recruiter_email"


async def test_send_recruiter_email_empty_address_returns_error() -> None:
    """Empty string recruiter_email_address also triggers the error path."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(email_address="")
    result = await send_recruiter_email(state)
    assert result.get("error_message") == "No recruiter email address"


async def test_send_recruiter_email_no_send_called_on_missing_address() -> None:
    """send_email must NOT be called when address is missing."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(email_address=None)
    send_mock = AsyncMock()
    with patch(_SEND_EMAIL_PATH, new=send_mock):
        await send_recruiter_email(state)

    send_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Never raises
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_never_raises_on_send_failure() -> None:
    """Even if send_email raises, the node must return an error dict."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL_PATH, new=AsyncMock(side_effect=Exception("resend down"))),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        result = await send_recruiter_email(state)

    assert isinstance(result, dict)
    assert result.get("current_node") == "send_recruiter_email"


async def test_send_recruiter_email_never_raises_on_audit_failure() -> None:
    """Even if write_audit_event raises, the node must return a dict."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state()
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=AsyncMock(return_value=_fake_rendered_email())),
        patch(_SEND_EMAIL_PATH, new=AsyncMock(return_value="re-msg-123")),
        patch(_AUDIT_PATH, new=AsyncMock(side_effect=Exception("audit down"))),
    ):
        result = await send_recruiter_email(state)

    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# Template key selection
# ---------------------------------------------------------------------------


async def test_send_recruiter_email_uses_state_template_key() -> None:
    """When recruiter_email_template_key is in state, render_by_key uses it."""
    from src.agent.nodes.send_recruiter_email import send_recruiter_email

    state = _base_state(template_key="agent_ended_placement_recruiter")
    render_mock = AsyncMock(return_value=_fake_rendered_email())
    with (
        patch(_SESSION_PATH, side_effect=_null_session),
        patch(_RENDER_PATH, new=render_mock),
        patch(_SEND_EMAIL_PATH, new=AsyncMock(return_value="re-msg-123")),
        patch(_AUDIT_PATH, new=AsyncMock()),
    ):
        await send_recruiter_email(state)

    _, kwargs = render_mock.call_args
    assert kwargs.get("template_key") == "agent_ended_placement_recruiter" or \
           render_mock.call_args.args[2] == "agent_ended_placement_recruiter"
