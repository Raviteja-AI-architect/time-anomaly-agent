"""Unit tests for src/agent/nodes/parse_reply.py

Spec: CLAUDE.md — "parse_reply maps state['inbound_sms_body'] → employee_reply_choice"

Routing table:
  '1' / 'will submit' / 'submitting' / 'yes'   → choice='1'
  '2' / 'already submitted' / 'submitted'       → choice='2'
  '3' / 'not active' / 'no longer'              → choice='3'
  '4' / anything else / unrecognized            → choice='4'

All DB interactions are mocked — these are pure unit tests (no Postgres).
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_NODE_MODULE = "src.agent.nodes.parse_reply"
_AUDIT_PATH = f"{_NODE_MODULE}.write_audit_event"
_SESSION_PATH = f"{_NODE_MODULE}.get_tenant_session"


@asynccontextmanager
async def _null_session(_tid):
    session = MagicMock()
    session.execute = AsyncMock()
    yield session


@pytest.fixture(autouse=True)
def _mock_parse_reply_session():
    with patch(_SESSION_PATH, new=_null_session):
        yield

_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()


def _base_state(inbound: str | None = None) -> dict:
    return {
        "alert_id": _ALERT_ID,
        "tenant_id": _TENANT_ID,
        "inbound_sms_body": inbound,
        "current_node": "wait_for_reply",
        "retry_count": 0,
    }


# ---------------------------------------------------------------------------
# Choice '1' — will submit variants
# ---------------------------------------------------------------------------


async def test_parse_reply_digit_one_maps_to_choice_1() -> None:
    """Bare digit '1' routes to employee_reply_choice='1'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("1")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "1"
    assert result.get("error_message") is None


async def test_parse_reply_will_submit_phrase_maps_to_choice_1() -> None:
    """'will submit' (case-insensitive, with extra whitespace) routes to choice='1'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("  Will Submit  ")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "1"


async def test_parse_reply_submitting_maps_to_choice_1() -> None:
    """'submitting' routes to choice='1'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("SUBMITTING")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "1"


async def test_parse_reply_yes_maps_to_choice_1() -> None:
    """'yes' routes to choice='1'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("YES")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "1"


# ---------------------------------------------------------------------------
# Choice '2' — already submitted variants
# ---------------------------------------------------------------------------


async def test_parse_reply_digit_two_maps_to_choice_2() -> None:
    """Bare digit '2' routes to choice='2'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("2")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "2"


async def test_parse_reply_already_submitted_phrase_maps_to_choice_2() -> None:
    """'already submitted' routes to choice='2'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("already submitted")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "2"


async def test_parse_reply_submitted_maps_to_choice_2() -> None:
    """'submitted' (past-tense, no 'will') routes to choice='2'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("  Submitted  ")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "2"


# ---------------------------------------------------------------------------
# Choice '3' — not active variants
# ---------------------------------------------------------------------------


async def test_parse_reply_digit_three_maps_to_choice_3() -> None:
    """Bare digit '3' routes to choice='3'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("3")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "3"


async def test_parse_reply_not_active_phrase_maps_to_choice_3() -> None:
    """'not active' routes to choice='3'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("not active")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "3"


async def test_parse_reply_no_longer_phrase_maps_to_choice_3() -> None:
    """'no longer' routes to choice='3'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("No Longer working there")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "3"


# ---------------------------------------------------------------------------
# Choice '4' — fallback / unrecognized
# ---------------------------------------------------------------------------


async def test_parse_reply_digit_four_maps_to_choice_4() -> None:
    """Bare digit '4' routes to choice='4'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("4")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "4"


async def test_parse_reply_unrecognized_text_maps_to_choice_4() -> None:
    """Gibberish or an unrecognized phrase routes to choice='4'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("I have no idea what this means lol")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "4"


async def test_parse_reply_empty_string_maps_to_choice_4() -> None:
    """Empty string routes to choice='4' (not an error — the body was set but blank)."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "4"


# ---------------------------------------------------------------------------
# None inbound_sms_body — error path
# ---------------------------------------------------------------------------


async def test_parse_reply_none_inbound_body_returns_error_message() -> None:
    """None inbound_sms_body sets error_message — no employee_reply_choice produced."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state(None)
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result.get("error_message") is not None
    assert result.get("employee_reply_choice") is None


async def test_parse_reply_none_inbound_body_never_raises() -> None:
    """None body must not propagate an exception — node contract: never raises."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state(None)
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)  # must not raise

    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# Whitespace stripping + case-insensitivity
# ---------------------------------------------------------------------------


async def test_parse_reply_strips_leading_trailing_whitespace() -> None:
    """Leading/trailing whitespace is stripped before matching."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("   1   ")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result["employee_reply_choice"] == "1"


async def test_parse_reply_is_case_insensitive() -> None:
    """Matching is case-insensitive — 'YES' and 'yes' both resolve to '1'."""
    from src.agent.nodes.parse_reply import parse_reply

    for body in ("yes", "YES", "Yes", "yEs"):
        state = _base_state(body)
        with patch(_AUDIT_PATH, new=AsyncMock()):
            result = await parse_reply(state)
        assert result["employee_reply_choice"] == "1", (
            f"Expected choice='1' for body={body!r}, got {result.get('employee_reply_choice')!r}"
        )


# ---------------------------------------------------------------------------
# Audit event written
# ---------------------------------------------------------------------------


async def test_parse_reply_writes_audit_event() -> None:
    """write_audit_event must be called exactly once per invocation."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("1")
    audit_mock = AsyncMock()
    with patch(_AUDIT_PATH, new=audit_mock):
        await parse_reply(state)

    audit_mock.assert_called_once()


async def test_parse_reply_audit_event_type_is_correct() -> None:
    """The audit event_type kwarg must be 'node.parse_reply'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("2")
    audit_mock = AsyncMock()
    with patch(_AUDIT_PATH, new=audit_mock):
        await parse_reply(state)

    _assert_audit_event_type(audit_mock, "node.parse_reply")


# ---------------------------------------------------------------------------
# current_node written
# ---------------------------------------------------------------------------


async def test_parse_reply_sets_current_node() -> None:
    """current_node in returned dict must equal 'parse_reply'."""
    from src.agent.nodes.parse_reply import parse_reply

    state = _base_state("3")
    with patch(_AUDIT_PATH, new=AsyncMock()):
        result = await parse_reply(state)

    assert result.get("current_node") == "parse_reply"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _assert_audit_event_type(mock: AsyncMock, expected_type: str) -> None:
    """Check that write_audit_event was called with event_type=expected_type
    (handles both positional and keyword call styles)."""
    assert mock.called, "write_audit_event was not called"
    args, kwargs = mock.call_args
    event_type_value = kwargs.get("event_type") or (args[2] if len(args) > 2 else None)
    assert event_type_value == expected_type, (
        f"Expected event_type={expected_type!r}, got {event_type_value!r}"
    )
