"""E2E: full graph flow — employee says 'not active' → HITL_PENDING → MANUALLY_RESOLVED.

Scenario
--------
1. Tenant + placement + A1 alert seeded in DB.
2. Graph runs with reply '3' ("not active") → request_human_dnw → HITL_PENDING.
3. HITL API: POST /alerts/{id}/confirm-bte-action  (human marked DNW in BTE).
4. HITL API: POST /alerts/{id}/resolve with MANUALLY_RESOLVED.
5. Final assertion: agent_alerts.state == 'CLOSED', resolution == 'MANUALLY_RESOLVED'.

External services mocked:
  - src.agent.nodes.send_sms.twilio_send_sms  (Twilio)
  - src.agent.timers.schedule_sla_timer        (SQS)
  - src.agent.graph.run_detectors              (returns pre-seeded alert)

HITL API is exercised via httpx AsyncClient against the real FastAPI app.
JWT is generated with a patched secret to keep the test self-contained.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import jwt as pyjwt
import pytest
from httpx import ASGITransport, AsyncClient

from tests.e2e.conftest import (
    admin_session,
    fetch_alert_state,
    seed_agent_alert,
    seed_placement,
    seed_tenant,
)

pytestmark = pytest.mark.asyncio

_PERIOD_END = date(2025, 3, 7)
_PHONE = "+15555550202"
_TEST_JWT_SECRET = "e2e-test-jwt-secret-phase8-xxxxxx"  # 38 chars ≥ 32-byte min


def _make_token(tenant_id: uuid.UUID, role: str = "manager") -> str:
    payload = {
        "sub": str(uuid.uuid4()),
        "tenant_id": str(tenant_id),
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return pyjwt.encode(payload, _TEST_JWT_SECRET, algorithm="HS256")


async def test_full_flow_human_dnw_manually_resolved() -> None:
    """Reply '3' → HITL_PENDING → confirm BTE action → MANUALLY_RESOLVED."""
    # ------------------------------------------------------------------ seed
    async with admin_session() as session:
        tenant_id = await seed_tenant(session)
        placement_id = await seed_placement(session, tenant_id)
        alert_id = await seed_agent_alert(
            session, tenant_id, placement_id, period_end=_PERIOD_END
        )

    from src.agent.graph import build_graph
    from src.sms.templates import first_miss_initial_sms
    from src.api.app import app

    outbound_body = first_miss_initial_sms(_PERIOD_END, "Alice Example")

    mock_run_detectors = AsyncMock(
        return_value={
            "detected_alert_ids": [str(alert_id)],
            "current_node": "run_detectors",
            "error_message": None,
        }
    )

    # Step 1: run graph → choice "3" → request_human_dnw → HITL_PENDING
    with (
        patch("src.agent.graph.run_detectors", mock_run_detectors),
        patch("src.agent.nodes.send_sms.twilio_send_sms", AsyncMock(return_value="SM_e2e_dnw")),
        patch("src.agent.timers.schedule_sla_timer", AsyncMock()),
    ):
        graph = build_graph()
        result = await graph.ainvoke(
            {
                "alert_id": alert_id,
                "tenant_id": tenant_id,
                "period_end_date": _PERIOD_END,
                "phone_number": _PHONE,
                "outbound_sms_body": outbound_body,
                "inbound_sms_body": "3",
            },
            config={"configurable": {"thread_id": str(uuid.uuid4())}},
        )

    assert result.get("error_message") is None, (
        f"Graph ended with error: {result.get('error_message')}"
    )
    assert result.get("alert_state") == "HITL_PENDING", (
        f"Expected HITL_PENDING after reply '3', got {result.get('alert_state')!r}"
    )

    # Step 2: HITL API — confirm the human performed the BTE action
    token = _make_token(tenant_id, role="manager")
    headers = {"Authorization": f"Bearer {token}"}

    with patch("src.api.deps.settings") as mock_settings:
        mock_settings.JWT_SECRET = _TEST_JWT_SECRET
        mock_settings.JWT_ALGORITHM = "HS256"

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            confirm_resp = await client.post(
                f"/api/v1/alerts/{alert_id}/confirm-bte-action",
                json={"action": "marked_dnw"},
                headers=headers,
            )
            assert confirm_resp.status_code == 200, confirm_resp.text
            confirm_data = confirm_resp.json()
            assert confirm_data["action"] == "marked_dnw"

            # Step 3: HITL API — resolve the alert
            resolve_resp = await client.post(
                f"/api/v1/alerts/{alert_id}/resolve",
                json={"resolution": "MANUALLY_RESOLVED", "note": "Human marked DNW in BTE."},
                headers=headers,
            )
            assert resolve_resp.status_code == 200, resolve_resp.text
            resolve_data = resolve_resp.json()
            assert resolve_data["resolution"] == "MANUALLY_RESOLVED"

    # --------------------------------------------------------- verify DB state
    async with admin_session() as session:
        final = await fetch_alert_state(session, alert_id)

    assert final["state"] == "CLOSED", (
        f"Expected CLOSED, got {final['state']!r}"
    )
    assert final["resolution"] == "MANUALLY_RESOLVED", (
        f"Expected MANUALLY_RESOLVED, got {final['resolution']!r}"
    )


async def test_hitl_pending_state_written_to_db() -> None:
    """After reply '3', agent_alerts.state must be HITL_PENDING before API calls."""
    async with admin_session() as session:
        tenant_id = await seed_tenant(session)
        placement_id = await seed_placement(session, tenant_id)
        alert_id = await seed_agent_alert(session, tenant_id, placement_id, period_end=_PERIOD_END)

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
        patch("src.agent.nodes.send_sms.twilio_send_sms", AsyncMock(return_value="SM_e2e_p")),
        patch("src.agent.timers.schedule_sla_timer", AsyncMock()),
    ):
        graph = build_graph()
        await graph.ainvoke(
            {
                "alert_id": alert_id,
                "tenant_id": tenant_id,
                "period_end_date": _PERIOD_END,
                "phone_number": _PHONE,
                "outbound_sms_body": outbound_body,
                "inbound_sms_body": "3",
            },
            config={"configurable": {"thread_id": str(uuid.uuid4())}},
        )

    async with admin_session() as session:
        final = await fetch_alert_state(session, alert_id)

    assert final["state"] == "HITL_PENDING"
