"""parse_reply node — maps inbound SMS body to employee_reply_choice.

Spec references:
  - CLAUDE.md: "parse_reply maps state['inbound_sms_body'] → employee_reply_choice"
  - nodes-builder contract: never raises; on error returns dict with error_message set.
  - CLAUDE.md hard rule #5: writes one agent_alert_events audit row before returning.

Routing table:
  '1': bare digit OR contains 'will submit' / 'submitting' / 'yes' / 'going to' / 'will do'
  '2': bare digit OR contains 'already submitted' / 'submitted' / 'already did' / 'already sent'
  '3': bare digit OR contains 'not active' / 'no longer' / 'placement ended' /
       'not working' / 'inactive'
  '4': bare digit '4', unrecognized text, or empty string (fallback)
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from src.agent.audit import write_audit_event
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session

# Keyword sets — order matters for multi-phrase matching (most specific first).
_CHOICE_1_PHRASES = frozenset({"will submit", "submitting", "yes", "going to", "will do"})
_CHOICE_2_PHRASES = frozenset({"already submitted", "submitted", "already did", "already sent"})
_CHOICE_3_PHRASES = frozenset(
    {"not active", "no longer", "placement ended", "not working", "inactive"}
)


def _classify(text: str) -> str:
    """Return the reply choice string for a normalised (stripped, lowercased) body.

    Args:
        text: The normalised inbound SMS body.

    Returns:
        One of '1', '2', '3', '4'.
    """
    if text == "1" or any(phrase in text for phrase in _CHOICE_1_PHRASES):
        return "1"
    if text == "2" or any(phrase in text for phrase in _CHOICE_2_PHRASES):
        return "2"
    if text == "3" or any(phrase in text for phrase in _CHOICE_3_PHRASES):
        return "3"
    # Bare '4', unrecognised text, and empty string all fall through here.
    return "4"


async def parse_reply(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Map inbound_sms_body to employee_reply_choice.

    This node is pure logic: no Bullhorn write, no BTE touch.  It opens no
    tenant DB session because it performs no DB reads.  write_audit_event is
    called with session=None; in tests the function is fully mocked so the
    sentinel never reaches the real INSERT path.

    Args:
        state: Current graph state.  Must contain alert_id, tenant_id, and
               optionally inbound_sms_body.

    Returns:
        A dict of state updates.  On success: employee_reply_choice, current_node,
        error_message=None.  If inbound_sms_body is None: error_message set,
        employee_reply_choice absent.  On unexpected exception: error dict.
    """
    alert_id: UUID = state["alert_id"]
    tenant_id: UUID = state["tenant_id"]
    body: str | None = state.get("inbound_sms_body")

    if body is None:
        # No reply in state — cannot classify; write no audit event and return error.
        return {
            "error_message": "No reply to parse",
            "current_node": "parse_reply",
        }

    try:
        normalised = body.strip().lower()
        choice = _classify(normalised)

        async with get_tenant_session(tenant_id) as session:
            await write_audit_event(
                session,
                tenant_id,
                alert_id,
                event_type="node.parse_reply",
                metadata={"raw_body": body, "choice": choice},
            )

        return {
            "employee_reply_choice": choice,
            "current_node": "parse_reply",
            "error_message": None,
        }

    except Exception as exc:  # noqa: BLE001
        return {
            "error_message": str(exc),
            "current_node": "parse_reply",
        }
