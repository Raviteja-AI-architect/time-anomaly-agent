"""SMS conversation state machine.

process_reply() is a pure function — easy to unit-test with no DB.
handle_inbound_reply() is the DB-aware wrapper used by the webhook and worker.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from src.db.session import get_tenant_session
from src.sms.templates import gather_end_reason_sms

# ---------------------------------------------------------------------------
# State constants
# ---------------------------------------------------------------------------

AWAITING_INITIAL = "AWAITING_INITIAL"
AWAITING_END_DATE = "AWAITING_END_DATE"
AWAITING_END_REASON = "AWAITING_END_REASON"
COMPLETED = "COMPLETED"
TIMED_OUT = "TIMED_OUT"

VALID_INITIAL_CHOICES: frozenset[str] = frozenset({"1", "2", "3", "4"})

END_REASON_TO_STATUS: dict[str, str] = {
    "1": "Completed",
    "2": "Terminated",
    "3": "Left on Assignment",
    "4": "Cancelled",
}

_DATE_FORMATS = (
    "%m/%d/%Y",
    "%m-%d-%Y",
    "%m/%d/%y",
    "%Y-%m-%d",
)

# ---------------------------------------------------------------------------
# NextAction dataclass
# ---------------------------------------------------------------------------


@dataclass
class NextAction:
    """Describes what the caller (webhook / worker) should do after processing a reply."""

    reply_sms: str | None = None
    resume_graph: bool = False
    reply_choice: str | None = None
    new_conversation_state: str | None = None
    placement_status: str | None = None
    parsed_end_date: date | None = None


# ---------------------------------------------------------------------------
# Pure state-machine logic
# ---------------------------------------------------------------------------


def _try_parse_date(raw: str) -> date | None:
    raw = raw.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def process_reply(
    conversation_state: str,
    body: str,
    turns: list[dict[str, Any]],
) -> NextAction:
    """Parse an inbound SMS body given the current conversation state.

    Pure function — no I/O.  Never raises.

    Args:
        conversation_state: One of the AWAITING_* / COMPLETED / TIMED_OUT constants.
        body: Raw text of the inbound message.
        turns: Current turn history (unused by logic, available for future enrichment).

    Returns:
        NextAction describing what the caller should do next.
    """
    choice = body.strip()

    if conversation_state == AWAITING_INITIAL:
        if choice in VALID_INITIAL_CHOICES:
            return NextAction(
                resume_graph=True,
                reply_choice=choice,
                new_conversation_state=COMPLETED,
            )
        return NextAction(
            reply_sms="Sorry, I didn't understand your reply. Please respond with 1, 2, 3, or 4.",
            new_conversation_state=AWAITING_INITIAL,
        )

    if conversation_state == AWAITING_END_DATE:
        parsed = _try_parse_date(choice)
        if parsed is not None:
            return NextAction(
                reply_sms=gather_end_reason_sms(),
                new_conversation_state=AWAITING_END_REASON,
                parsed_end_date=parsed,
            )
        return NextAction(
            reply_sms="Sorry, I couldn't read that date. Please reply with a date like MM/DD/YYYY.",
            new_conversation_state=AWAITING_END_DATE,
        )

    if conversation_state == AWAITING_END_REASON:
        if choice in END_REASON_TO_STATUS:
            return NextAction(
                resume_graph=True,
                reply_choice=choice,
                placement_status=END_REASON_TO_STATUS[choice],
                new_conversation_state=COMPLETED,
            )
        return NextAction(
            reply_sms="Sorry, I didn't understand your reply. Please respond with 1, 2, 3, or 4.",
            new_conversation_state=AWAITING_END_REASON,
        )

    # COMPLETED, TIMED_OUT, or unknown state — no action
    return NextAction(new_conversation_state=conversation_state)


# ---------------------------------------------------------------------------
# DB-aware wrapper
# ---------------------------------------------------------------------------

_LOAD_CONV = text(
    """
    SELECT id, tenant_id, alert_id, phone_number, conversation_state, turns
    FROM sms_conversations
    WHERE id = :conversation_id
      AND tenant_id = :tenant_id
    """
)

_UPDATE_CONV = text(
    """
    UPDATE sms_conversations
    SET conversation_state = :new_state,
        turns              = :turns,
        last_inbound_at    = now()
    WHERE id = :conversation_id
      AND tenant_id = :tenant_id
    """
).bindparams(bindparam("turns", type_=JSONB()))


async def handle_inbound_reply(
    tenant_id: UUID,
    conversation_id: UUID,
    body: str,
) -> NextAction:
    """Load the sms_conversation row, process the reply, and persist state changes.

    Args:
        tenant_id: Owning tenant UUID.
        conversation_id: Primary key of the sms_conversations row.
        body: Raw text of the inbound SMS.

    Returns:
        NextAction describing what the webhook/worker layer should do next.
        Returns an empty NextAction when the conversation row is not found.
    """
    async with get_tenant_session(tenant_id) as session:
        row = (
            await session.execute(
                _LOAD_CONV,
                {"conversation_id": str(conversation_id), "tenant_id": str(tenant_id)},
            )
        ).fetchone()

        if row is None:
            return NextAction()

        conversation_state: str = row.conversation_state
        turns: list[dict[str, Any]] = list(row.turns or [])

        action = process_reply(conversation_state, body, turns)

        turns.append({"direction": "inbound", "body": body})
        if action.reply_sms:
            turns.append({"direction": "outbound", "body": action.reply_sms})

        new_state = action.new_conversation_state or conversation_state
        await session.execute(
            _UPDATE_CONV,
            {
                "new_state": new_state,
                "turns": turns,
                "conversation_id": str(conversation_id),
                "tenant_id": str(tenant_id),
            },
        )

    return action
