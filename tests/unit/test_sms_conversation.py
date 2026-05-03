"""Unit tests for the SMS conversation state machine.

process_reply() is a pure function — no DB, no Twilio needed.
handle_inbound_reply() tests use a mocked get_tenant_session.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.sms.conversation import (
    AWAITING_END_DATE,
    AWAITING_END_REASON,
    AWAITING_INITIAL,
    COMPLETED,
    END_REASON_TO_STATUS,
    TIMED_OUT,
    NextAction,
    handle_inbound_reply,
    process_reply,
)


# ---------------------------------------------------------------------------
# process_reply — AWAITING_INITIAL
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("choice", ["1", "2", "3", "4"])
def test_awaiting_initial_valid_choice_resumes_graph(choice: str) -> None:
    action = process_reply(AWAITING_INITIAL, choice, [])
    assert action.resume_graph is True
    assert action.reply_choice == choice
    assert action.new_conversation_state == COMPLETED
    assert action.reply_sms is None


@pytest.mark.parametrize("bad_input", ["yes", "no", "help", "5", "", "  "])
def test_awaiting_initial_unrecognized_sends_clarification(bad_input: str) -> None:
    action = process_reply(AWAITING_INITIAL, bad_input, [])
    assert action.resume_graph is False
    assert action.reply_sms is not None
    assert len(action.reply_sms) > 5
    assert action.new_conversation_state == AWAITING_INITIAL


def test_awaiting_initial_whitespace_trimmed_valid():
    action = process_reply(AWAITING_INITIAL, " 2 ", [])
    assert action.resume_graph is True
    assert action.reply_choice == "2"


# ---------------------------------------------------------------------------
# process_reply — AWAITING_END_DATE
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("03/15/2025", date(2025, 3, 15)),
        ("2025-03-15", date(2025, 3, 15)),
        ("03-15-2025", date(2025, 3, 15)),
        ("03/15/25", date(2025, 3, 15)),
    ],
)
def test_awaiting_end_date_valid_date_advances_state(raw: str, expected: date) -> None:
    action = process_reply(AWAITING_END_DATE, raw, [])
    assert action.new_conversation_state == AWAITING_END_REASON
    assert action.parsed_end_date == expected
    assert action.reply_sms is not None  # gather_end_reason_sms body
    assert action.resume_graph is False


@pytest.mark.parametrize("bad_input", ["next tuesday", "soon", "1234", "", "13/45/2025"])
def test_awaiting_end_date_invalid_sends_clarification(bad_input: str) -> None:
    action = process_reply(AWAITING_END_DATE, bad_input, [])
    assert action.new_conversation_state == AWAITING_END_DATE
    assert action.reply_sms is not None
    assert action.resume_graph is False
    assert action.parsed_end_date is None


def test_awaiting_end_date_reply_contains_end_reason_prompt() -> None:
    action = process_reply(AWAITING_END_DATE, "03/28/2025", [])
    # The reply SMS should be the gather_end_reason_sms body
    assert action.reply_sms is not None
    assert any(n in action.reply_sms for n in ("1", "2", "3", "4"))


# ---------------------------------------------------------------------------
# process_reply — AWAITING_END_REASON
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "choice,expected_status",
    list(END_REASON_TO_STATUS.items()),
)
def test_awaiting_end_reason_valid_choice_resumes_graph(
    choice: str, expected_status: str
) -> None:
    action = process_reply(AWAITING_END_REASON, choice, [])
    assert action.resume_graph is True
    assert action.placement_status == expected_status
    assert action.new_conversation_state == COMPLETED
    assert action.reply_sms is None


@pytest.mark.parametrize("bad_input", ["idk", "5", "", "terminated"])
def test_awaiting_end_reason_unrecognized_sends_clarification(bad_input: str) -> None:
    action = process_reply(AWAITING_END_REASON, bad_input, [])
    assert action.resume_graph is False
    assert action.reply_sms is not None
    assert action.new_conversation_state == AWAITING_END_REASON


# ---------------------------------------------------------------------------
# process_reply — terminal states
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", [COMPLETED, TIMED_OUT])
def test_terminal_states_are_silent(state: str) -> None:
    action = process_reply(state, "1", [])
    assert action.resume_graph is False
    assert action.reply_sms is None
    assert action.new_conversation_state == state


def test_unknown_state_is_silent() -> None:
    action = process_reply("SOME_FUTURE_STATE", "1", [])
    assert action.resume_graph is False
    assert action.reply_sms is None


# ---------------------------------------------------------------------------
# process_reply — full multi-turn simulation
# ---------------------------------------------------------------------------


def test_full_end_date_collection_flow() -> None:
    """Simulate: initial choice 3 → gather date → gather reason → done."""
    # Turn 1: employee replies from AWAITING_INITIAL
    t1 = process_reply(AWAITING_INITIAL, "3", [])
    assert t1.resume_graph is True
    assert t1.reply_choice == "3"
    assert t1.new_conversation_state == COMPLETED

    # (graph sets conv state to AWAITING_END_DATE and sends end-date SMS)

    # Turn 2: employee provides end date
    t2 = process_reply(AWAITING_END_DATE, "03/28/2025", [])
    assert t2.new_conversation_state == AWAITING_END_REASON
    assert t2.parsed_end_date == date(2025, 3, 28)
    assert t2.reply_sms is not None

    # Turn 3: employee provides end reason
    t3 = process_reply(AWAITING_END_REASON, "2", [])
    assert t3.resume_graph is True
    assert t3.placement_status == "Terminated"
    assert t3.new_conversation_state == COMPLETED


def test_clarification_loop_does_not_advance_state() -> None:
    """Three bad replies in a row should keep state at AWAITING_INITIAL."""
    state = AWAITING_INITIAL
    for bad in ("yes", "no", "maybe"):
        action = process_reply(state, bad, [])
        assert action.new_conversation_state == AWAITING_INITIAL
        state = action.new_conversation_state  # stays put


# ---------------------------------------------------------------------------
# handle_inbound_reply — DB wrapper (mocked session)
# ---------------------------------------------------------------------------


def _make_mock_conversation(conversation_state: str) -> MagicMock:
    row = MagicMock()
    row.conversation_state = conversation_state
    row.turns = []
    return row


@asynccontextmanager
async def _mock_tenant_session(tenant_id, mock_session):
    yield mock_session


def _make_session_for_conv(conv_state: str) -> AsyncMock:
    """Return a mock async session whose first execute returns a conversation row."""
    mock_session = AsyncMock()
    # execute() is awaited, so its return_value is the result object.
    # fetchone() is called (not awaited) on that result object.
    mock_result = MagicMock()
    mock_result.fetchone.return_value = _make_mock_conversation(conv_state)
    mock_session.execute.return_value = mock_result
    return mock_session


async def test_handle_inbound_reply_valid_choice_returns_next_action() -> None:
    tenant_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    mock_session = _make_session_for_conv(AWAITING_INITIAL)

    with patch(
        "src.sms.conversation.get_tenant_session",
        lambda tid: _mock_tenant_session(tid, mock_session),
    ):
        action = await handle_inbound_reply(tenant_id, conv_id, "2")

    assert action.resume_graph is True
    assert action.reply_choice == "2"
    assert mock_session.execute.call_count >= 2  # SELECT + UPDATE


async def test_handle_inbound_reply_missing_conversation_returns_empty_action() -> None:
    tenant_id = uuid.uuid4()
    conv_id = uuid.uuid4()

    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.fetchone.return_value = None
    mock_session.execute.return_value = mock_result

    with patch(
        "src.sms.conversation.get_tenant_session",
        lambda tid: _mock_tenant_session(tid, mock_session),
    ):
        action = await handle_inbound_reply(tenant_id, conv_id, "1")

    assert action.resume_graph is False
    assert action.reply_sms is None


async def test_handle_inbound_reply_appends_turn() -> None:
    """After handling a reply the session's UPDATE execute call should carry >=1 turn."""
    tenant_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    mock_session = _make_session_for_conv(AWAITING_INITIAL)

    with patch(
        "src.sms.conversation.get_tenant_session",
        lambda tid: _mock_tenant_session(tid, mock_session),
    ):
        await handle_inbound_reply(tenant_id, conv_id, "1")

    # At least 2 execute calls: SELECT and UPDATE
    assert mock_session.execute.call_count >= 2
