"""E2E: full graph flow — employee says 'will submit' → EMPLOYEE_CORRECTED.

Scenario
--------
1. Tenant + placement + A1 alert seeded in DB (no timesheet for the period).
2. Graph runs with mocked Twilio / SQS / Resend — no real outbound traffic.
3. Employee reply '1' ("will submit") is pre-populated in initial state.
4. Graph path: load_alert → run_detectors (mocked) → send_sms → wait_for_reply
               → parse_reply → send_recruiter_email → set_resolution_state
               → close_alert
5. Final assertion: agent_alerts.state == 'EMPLOYEE_CORRECTED'.

External services mocked:
  - src.agent.nodes.send_sms.twilio_send_sms        (Twilio)
  - src.agent.timers.schedule_sla_timer              (SQS)
  - src.agent.nodes.send_recruiter_email.send_email  (Resend API)
  - src.agent.graph.run_detectors                    (returns pre-seeded alert)
"""

from __future__ import annotations

import uuid
from datetime import date
from unittest.mock import AsyncMock, patch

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
_PHONE = "+15555550101"
_RECRUITER_EMAIL = "recruiter@example.com"


async def test_full_flow_employee_corrected() -> None:
    """Reply '1' closes alert with resolution EMPLOYEE_CORRECTED."""
    # ------------------------------------------------------------------ seed
    async with admin_session() as session:
        tenant_id = await seed_tenant(session)
        placement_id = await seed_placement(session, tenant_id)
        alert_id = await seed_agent_alert(
            session, tenant_id, placement_id, period_end=_PERIOD_END
        )

    from src.agent.graph import build_graph
    from src.sms.templates import first_miss_initial_sms

    outbound_body = first_miss_initial_sms(_PERIOD_END, "Alice Example")

    mock_run_detectors = AsyncMock(
        return_value={
            "detected_alert_ids": [str(alert_id)],
            "current_node": "run_detectors",
            "error_message": None,
        }
    )

    with (
        patch("src.agent.graph.run_detectors", mock_run_detectors),
        patch("src.agent.nodes.send_sms.twilio_send_sms", AsyncMock(return_value="SM_e2e_01")),
        patch("src.agent.timers.schedule_sla_timer", AsyncMock()),
        patch("src.agent.nodes.send_recruiter_email.send_email", AsyncMock(return_value="msg_e2e_01")),
    ):
        graph = build_graph()
        result = await graph.ainvoke(
            {
                "alert_id": alert_id,
                "tenant_id": tenant_id,
                "period_end_date": _PERIOD_END,
                "phone_number": _PHONE,
                "outbound_sms_body": outbound_body,
                "inbound_sms_body": "1",
                "recruiter_email_address": _RECRUITER_EMAIL,
            },
            config={"configurable": {"thread_id": str(uuid.uuid4())}},
        )

    assert result.get("error_message") is None, (
        f"Graph ended with error: {result.get('error_message')}"
    )

    # --------------------------------------------------------- verify DB state
    async with admin_session() as session:
        final = await fetch_alert_state(session, alert_id)

    assert final["state"] == "EMPLOYEE_CORRECTED", (
        f"Expected EMPLOYEE_CORRECTED, got {final['state']!r}"
    )


async def test_employee_corrected_twilio_call_captured() -> None:
    """Twilio send is called exactly once with the correct phone number."""
    async with admin_session() as session:
        tenant_id = await seed_tenant(session)
        placement_id = await seed_placement(session, tenant_id)
        alert_id = await seed_agent_alert(session, tenant_id, placement_id, period_end=_PERIOD_END)

    from src.agent.graph import build_graph
    from src.sms.templates import first_miss_initial_sms

    outbound_body = first_miss_initial_sms(_PERIOD_END, "Alice Example")
    twilio_mock = AsyncMock(return_value="SM_e2e_02")

    mock_run_detectors = AsyncMock(
        return_value={
            "detected_alert_ids": [str(alert_id)],
            "current_node": "run_detectors",
            "error_message": None,
        }
    )

    with (
        patch("src.agent.graph.run_detectors", mock_run_detectors),
        patch("src.agent.nodes.send_sms.twilio_send_sms", twilio_mock),
        patch("src.agent.timers.schedule_sla_timer", AsyncMock()),
        patch("src.agent.nodes.send_recruiter_email.send_email", AsyncMock()),
    ):
        graph = build_graph()
        await graph.ainvoke(
            {
                "alert_id": alert_id,
                "tenant_id": tenant_id,
                "period_end_date": _PERIOD_END,
                "phone_number": _PHONE,
                "outbound_sms_body": outbound_body,
                "inbound_sms_body": "1",
                "recruiter_email_address": _RECRUITER_EMAIL,
            },
            config={"configurable": {"thread_id": str(uuid.uuid4())}},
        )

    twilio_mock.assert_called_once()
    _args, kwargs = twilio_mock.call_args
    assert kwargs.get("to_phone") == _PHONE or _PHONE in str(twilio_mock.call_args)
