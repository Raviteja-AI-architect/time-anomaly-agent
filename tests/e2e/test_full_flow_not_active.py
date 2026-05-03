"""E2E: full graph flow — placement no longer active → BH writes → AGENT_AUTO_RESOLVED.

Scenario
--------
When an employee is no longer active on a placement, the agent:
  1. Updates the placement end date in Bullhorn (update_placement_end_date).
  2. Updates the placement status to Completed (update_placement_status).
  3. Adds a closure note (add_placement_note).
  4. Closes the alert with resolution=AGENT_AUTO_RESOLVED.

The BH write nodes are stubs (SELECT 1) so no real Bullhorn API calls are made.
The test seeds the alert, runs each node directly with appropriate state,
and verifies the final DB state.

This simulates the outcome of a multi-turn SMS conversation where the agent
collected the employee's last date and reason, then performed the BH writes.
State fields new_placement_end_date, new_placement_status, and
placement_note_text represent data gathered during that conversation.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from tests.e2e.conftest import (
    admin_session,
    fetch_alert_state,
    seed_agent_alert,
    seed_placement,
    seed_tenant,
)

pytestmark = pytest.mark.asyncio

_PERIOD_END = date(2025, 3, 7)
_LAST_DAY = date(2025, 3, 5)


async def test_full_flow_not_active_agent_auto_resolved() -> None:
    """BH writes complete → set_resolution_state → close_alert → AGENT_AUTO_RESOLVED."""
    # ------------------------------------------------------------------ seed
    async with admin_session() as session:
        tenant_id = await seed_tenant(session)
        placement_id = await seed_placement(session, tenant_id)
        alert_id = await seed_agent_alert(
            session,
            tenant_id,
            placement_id,
            state="AGENT_PROCESSING",
            period_end=_PERIOD_END,
        )

    from src.agent.nodes.add_placement_note import add_placement_note
    from src.agent.nodes.close_alert import close_alert
    from src.agent.nodes.set_resolution_state import set_resolution_state
    from src.agent.nodes.update_placement_end_date import update_placement_end_date
    from src.agent.nodes.update_placement_status import update_placement_status

    base_state = {
        "alert_id": alert_id,
        "tenant_id": tenant_id,
        "placement_id": placement_id,
        "period_end_date": _PERIOD_END,
        "alert_state": "AGENT_PROCESSING",
        "confirm_intent_confirmed": True,
        "new_placement_end_date": _LAST_DAY,
        "new_placement_status": "Completed",
        "placement_note_text": "Employee confirmed: no longer on assignment as of 03/05/2025.",
    }

    # BH write 1: update end date
    r1 = await update_placement_end_date({**base_state, "pending_bh_action": "update_placement_end_date"})
    assert r1.get("error_message") is None, f"update_placement_end_date failed: {r1}"

    # BH write 2: update status
    r2 = await update_placement_status({**base_state, "pending_bh_action": "update_placement_status"})
    assert r2.get("error_message") is None, f"update_placement_status failed: {r2}"

    # BH write 3: add note
    r3 = await add_placement_note({**base_state, "pending_bh_action": "add_placement_note"})
    assert r3.get("error_message") is None, f"add_placement_note failed: {r3}"

    # Resolve: set_resolution_state (pending_bh_action set → AGENT_AUTO_RESOLVED)
    r4 = await set_resolution_state(
        {**base_state, "pending_bh_action": "update_placement_end_date"}
    )
    assert r4.get("error_message") is None, f"set_resolution_state failed: {r4}"
    assert r4["alert_state"] == "AGENT_AUTO_RESOLVED", (
        f"Expected AGENT_AUTO_RESOLVED, got {r4['alert_state']!r}"
    )

    # Close: write AGENT_AUTO_RESOLVED to DB
    r5 = await close_alert({**base_state, "alert_state": "AGENT_AUTO_RESOLVED"})
    assert r5.get("error_message") is None, f"close_alert failed: {r5}"

    # --------------------------------------------------------- verify DB state
    async with admin_session() as session:
        final = await fetch_alert_state(session, alert_id)

    assert final["state"] == "AGENT_AUTO_RESOLVED", (
        f"Expected AGENT_AUTO_RESOLVED, got {final['state']!r}"
    )


async def test_all_three_bh_write_nodes_succeed() -> None:
    """Each BH write node runs without error on a real tenant session (stubs SELECT 1)."""
    async with admin_session() as session:
        tenant_id = await seed_tenant(session)
        placement_id = await seed_placement(session, tenant_id)
        alert_id = await seed_agent_alert(
            session, tenant_id, placement_id, state="AGENT_PROCESSING", period_end=_PERIOD_END
        )

    from src.agent.nodes.add_placement_note import add_placement_note
    from src.agent.nodes.update_placement_end_date import update_placement_end_date
    from src.agent.nodes.update_placement_status import update_placement_status

    state = {
        "alert_id": alert_id,
        "tenant_id": tenant_id,
        "placement_id": placement_id,
        "period_end_date": _PERIOD_END,
        "alert_state": "AGENT_PROCESSING",
        "confirm_intent_confirmed": True,
        "new_placement_end_date": _LAST_DAY,
        "new_placement_status": "Completed",
        "placement_note_text": "Placement ended by agent — not active.",
    }

    results = [
        ("update_placement_end_date", await update_placement_end_date({**state, "pending_bh_action": "update_placement_end_date"})),
        ("update_placement_status",   await update_placement_status({**state, "pending_bh_action": "update_placement_status"})),
        ("add_placement_note",        await add_placement_note({**state, "pending_bh_action": "add_placement_note"})),
    ]

    for node_name, result in results:
        assert result.get("error_message") is None, (
            f"{node_name} returned error: {result.get('error_message')}"
        )
        assert result.get("current_node") == node_name
