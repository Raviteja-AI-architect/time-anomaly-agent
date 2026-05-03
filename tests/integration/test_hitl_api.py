"""Integration tests for the HITL Dashboard API.

FastAPI app is constructed in-process. DB sessions are mocked — no real DB or
network calls are made. JWT tokens are generated with a known test secret to
keep tests self-contained.

Endpoints under test:
  POST /api/v1/auth/login
  GET  /api/v1/alerts
  GET  /api/v1/alerts/{id}
  POST /api/v1/alerts/{id}/confirm-bte-action
  POST /api/v1/alerts/{id}/resolve
  GET  /api/v1/alerts/{id}/bte-deeplink
"""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import jwt as pyjwt
from contextlib import ExitStack
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_JWT_SECRET = "test-hitl-secret-for-tests-only-xx"  # 34 bytes ≥ 32-byte minimum
_TENANT_ID = uuid.uuid4()
_USER_ID = uuid.uuid4()
_ALERT_ID = uuid.uuid4()
_PLACEMENT_ID = uuid.uuid4()
_CONV_ID = uuid.uuid4()

_FAKE_HASHED_PW = "$2b$12$fakehash.thatpasslibwontverify.butwepatchwhereneeded"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_app() -> FastAPI:
    from src.api.auth import router as auth_router
    from src.api.hitl import router as hitl_router

    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(hitl_router)
    return app


def _token(role: str = "manager", tenant_id: uuid.UUID = _TENANT_ID) -> str:
    payload = {
        "sub": str(_USER_ID),
        "tenant_id": str(tenant_id),
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=8),
    }
    return pyjwt.encode(payload, _JWT_SECRET, algorithm="HS256")


def _auth(role: str = "manager") -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(role)}"}


def _fake_alert_row() -> MagicMock:
    row = MagicMock()
    row.id = str(_ALERT_ID)
    row.alert_type = "A1"
    row.severity = "MEDIUM"
    row.state = "HITL_PENDING"
    row.resolution = None
    row.pay_period_start = date(2025, 1, 1)
    row.pay_period_end = date(2025, 1, 5)
    row.detected_at = datetime(2025, 1, 6, tzinfo=timezone.utc)
    row.outreach_sent_at = None
    row.escalated_at = None
    row.resolved_at = None
    row.trigger_context = '{"test": true}'
    row.langgraph_thread_id = None
    row.placement_id = str(_PLACEMENT_ID)
    row.candidate_name = "Alice Smith"
    row.job_title = "Software Engineer"
    row.client_name = "Acme Corp"
    row.bullhorn_id = "BH-12345"
    return row


def _fake_event_row() -> MagicMock:
    row = MagicMock()
    row.id = str(uuid.uuid4())
    row.event_type = "node.request_human_dnw"
    row.actor_type = "agent"
    row.actor_id = "time_anomaly"
    row.metadata = json.dumps({
        "hitl_recommended_action": "Mark timesheet DNW in BTE",
        "hitl_deeplink_url": "https://app.bullhornstaffing.com/...",
    })
    row.created_at = datetime(2025, 1, 6, 12, 0, tzinfo=timezone.utc)
    return row


@asynccontextmanager
async def _null_tenant_session(_tid: Any):
    sess = AsyncMock()
    yield sess


# ---------------------------------------------------------------------------
# Patch helpers
# ---------------------------------------------------------------------------


def _patch_settings() -> ExitStack:
    """Patch JWT settings in both deps and auth to use the test secret."""
    mock_s = MagicMock(JWT_SECRET=_JWT_SECRET, JWT_ALGORITHM="HS256", JWT_EXPIRE_MINUTES=480)
    stack = ExitStack()
    stack.enter_context(patch("src.api.deps.settings", mock_s))
    stack.enter_context(patch("src.api.auth.settings", mock_s))
    return stack


# ---------------------------------------------------------------------------
# Auth: POST /api/v1/auth/login
# ---------------------------------------------------------------------------


async def test_login_valid_credentials() -> None:
    app = _make_app()
    tenant_row = MagicMock()
    tenant_row.__getitem__ = lambda self, i: str(_TENANT_ID)

    from passlib.context import CryptContext
    _pwd = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
    real_hash = _pwd.hash("correct-password")

    user_row = MagicMock()
    user_row.id = str(_USER_ID)
    user_row.hashed_password = real_hash
    user_row.role = "manager"
    user_row.is_active = True

    call_count = [0]

    @asynccontextmanager
    async def _admin():
        sess = AsyncMock()

        async def _execute(*args, **kwargs):
            call_count[0] += 1
            result = MagicMock()
            if call_count[0] == 1:
                result.fetchone.return_value = tenant_row
            else:
                result.fetchone.return_value = user_row
            return result

        sess.execute.side_effect = _execute
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.auth.get_admin_session", _admin),
        ):
            resp = await client.post(
                "/api/v1/auth/login",
                json={"email": "admin@example.com", "password": "correct-password", "tenant_slug": "acme"},
            )

    assert resp.status_code == 200
    body = resp.json()
    assert "access_token" in body
    assert body["role"] == "manager"
    assert "tenant_id" in body


async def test_login_wrong_password() -> None:
    app = _make_app()
    tenant_row = MagicMock()
    tenant_row.__getitem__ = lambda self, i: str(_TENANT_ID)

    from passlib.context import CryptContext
    _pwd = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
    real_hash = _pwd.hash("correct-password")

    user_row = MagicMock()
    user_row.id = str(_USER_ID)
    user_row.hashed_password = real_hash
    user_row.role = "manager"
    user_row.is_active = True

    call_count = [0]

    @asynccontextmanager
    async def _admin():
        sess = AsyncMock()

        async def _execute(*args, **kwargs):
            call_count[0] += 1
            result = MagicMock()
            if call_count[0] == 1:
                result.fetchone.return_value = tenant_row
            else:
                result.fetchone.return_value = user_row
            return result

        sess.execute.side_effect = _execute
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.auth.get_admin_session", _admin),
        ):
            resp = await client.post(
                "/api/v1/auth/login",
                json={"email": "admin@example.com", "password": "WRONG", "tenant_slug": "acme"},
            )

    assert resp.status_code == 401


async def test_login_unknown_tenant() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _admin():
        sess = AsyncMock()
        result = MagicMock()
        result.fetchone.return_value = None  # tenant not found
        sess.execute.return_value = result
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.auth.get_admin_session", _admin),
        ):
            resp = await client.post(
                "/api/v1/auth/login",
                json={"email": "admin@example.com", "password": "pw", "tenant_slug": "no-such-tenant"},
            )

    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Auth guards
# ---------------------------------------------------------------------------


async def test_alerts_no_auth_returns_401_or_403() -> None:
    """Unauthenticated request is rejected (HTTPBearer returns 401/403 depending on FastAPI version)."""
    app = _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with _patch_settings():
            resp = await client.get("/api/v1/alerts")
    assert resp.status_code in (401, 403)


async def test_alerts_invalid_token_returns_401() -> None:
    app = _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _null_tenant_session),
        ):
            resp = await client.get(
                "/api/v1/alerts",
                headers={"Authorization": "Bearer not-a-valid-jwt"},
            )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/alerts — queue list
# ---------------------------------------------------------------------------


async def test_alerts_list_returns_paginated_results() -> None:
    app = _make_app()
    alert_row = _fake_alert_row()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        call_no = [0]

        async def _execute(*args, **kwargs):
            call_no[0] += 1
            result = MagicMock()
            if call_no[0] == 1:
                result.scalar.return_value = 1  # COUNT(*)
            else:
                result.fetchall.return_value = [alert_row]
            return result

        sess.execute.side_effect = _execute
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.get("/api/v1/alerts", headers=_auth("viewer"))

    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert len(body["items"]) == 1
    assert body["items"][0]["candidate_name"] == "Alice Smith"


async def test_alerts_list_filter_by_state() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        call_no = [0]

        async def _execute(*args, **kwargs):
            call_no[0] += 1
            result = MagicMock()
            if call_no[0] == 1:
                result.scalar.return_value = 0
            else:
                result.fetchall.return_value = []
            return result

        sess.execute.side_effect = _execute
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.get("/api/v1/alerts?state=HITL_PENDING", headers=_auth())

    assert resp.status_code == 200
    assert resp.json()["total"] == 0


async def test_alerts_list_filter_by_severity() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        call_no = [0]

        async def _execute(*args, **kwargs):
            call_no[0] += 1
            result = MagicMock()
            if call_no[0] == 1:
                result.scalar.return_value = 0
            else:
                result.fetchall.return_value = []
            return result

        sess.execute.side_effect = _execute
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.get("/api/v1/alerts?severity=HIGH", headers=_auth())

    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# GET /api/v1/alerts/{id} — detail
# ---------------------------------------------------------------------------


async def test_alert_detail_found() -> None:
    app = _make_app()
    alert_row = _fake_alert_row()
    event_row = _fake_event_row()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        call_no = [0]

        async def _execute(*args, **kwargs):
            call_no[0] += 1
            result = MagicMock()
            if call_no[0] == 1:
                result.fetchone.return_value = alert_row   # alert detail
            elif call_no[0] == 2:
                result.fetchone.return_value = None         # no sms_conversation
            else:
                result.fetchall.return_value = [event_row]  # events
            return result

        sess.execute.side_effect = _execute
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.get(f"/api/v1/alerts/{_ALERT_ID}", headers=_auth())

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(_ALERT_ID)
    assert body["candidate_name"] == "Alice Smith"
    assert body["sms_conversation"] is None
    assert len(body["events"]) == 1


async def test_alert_detail_not_found() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        result = MagicMock()
        result.fetchone.return_value = None
        sess.execute.return_value = result
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.get(f"/api/v1/alerts/{uuid.uuid4()}", headers=_auth())

    assert resp.status_code == 404


async def test_alert_detail_rls_scoping() -> None:
    """get_tenant_session must be called with tenant_id from the JWT, not a raw value."""
    app = _make_app()
    captured_tid: list[Any] = []

    @asynccontextmanager
    async def _session(tid: Any):
        captured_tid.append(tid)
        sess = AsyncMock()
        result = MagicMock()
        result.fetchone.return_value = None  # alert hidden by RLS → 404
        sess.execute.return_value = result
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            await client.get(f"/api/v1/alerts/{_ALERT_ID}", headers=_auth())

    assert len(captured_tid) == 1
    assert str(captured_tid[0]) == str(_TENANT_ID)


# ---------------------------------------------------------------------------
# POST /api/v1/alerts/{id}/confirm-bte-action
# ---------------------------------------------------------------------------


async def test_confirm_bte_action_marked_dnw() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        result = MagicMock()
        result.rowcount = 1
        sess.execute.return_value = result
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/confirm-bte-action",
                json={"action": "marked_dnw"},
                headers=_auth("manager"),
            )

    assert resp.status_code == 200
    assert resp.json()["alert_id"] == str(_ALERT_ID)


async def test_confirm_bte_action_reversed_dnw() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        sess.execute.return_value = MagicMock()
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/confirm-bte-action",
                json={"action": "reversed_dnw"},
                headers=_auth("manager"),
            )

    assert resp.status_code == 200


async def test_confirm_bte_action_viewer_forbidden() -> None:
    app = _make_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with _patch_settings():
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/confirm-bte-action",
                json={"action": "marked_dnw"},
                headers=_auth("viewer"),
            )

    assert resp.status_code == 403


async def test_confirm_bte_action_invalid_action() -> None:
    app = _make_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with _patch_settings():
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/confirm-bte-action",
                json={"action": "do_something_else"},
                headers=_auth("manager"),
            )

    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# POST /api/v1/alerts/{id}/resolve
# ---------------------------------------------------------------------------


async def test_resolve_manually_resolved() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        result = MagicMock()
        result.rowcount = 1
        sess.execute.return_value = result
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/resolve",
                json={"resolution": "MANUALLY_RESOLVED", "note": "Resolved by recruiter"},
                headers=_auth("manager"),
            )

    assert resp.status_code == 200
    assert resp.json()["resolution"] == "MANUALLY_RESOLVED"


async def test_resolve_permanent_exception_writes_registry() -> None:
    app = _make_app()
    execute_calls: list[tuple] = []

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()

        async def _execute(stmt, params=None, **kw):
            execute_calls.append((str(stmt), params))
            return MagicMock()

        sess.execute.side_effect = _execute
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/resolve",
                json={"resolution": "PERMANENT_EXCEPTION", "note": "Permanent waiver"},
                headers=_auth("admin"),
            )

    assert resp.status_code == 200
    assert resp.json()["resolution"] == "PERMANENT_EXCEPTION"
    # Verify exception_registry INSERT was among the SQL calls
    all_sql = " ".join(sql for sql, _ in execute_calls)
    assert "exception_registry" in all_sql.lower()


async def test_resolve_cycle_exception() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        sess.execute.return_value = MagicMock()
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/resolve",
                json={"resolution": "CYCLE_EXCEPTION", "note": "One-off cycle waiver"},
                headers=_auth("manager"),
            )

    assert resp.status_code == 200
    assert resp.json()["resolution"] == "CYCLE_EXCEPTION"


async def test_resolve_viewer_forbidden() -> None:
    app = _make_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with _patch_settings():
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/resolve",
                json={"resolution": "MANUALLY_RESOLVED", "note": ""},
                headers=_auth("viewer"),
            )

    assert resp.status_code == 403


async def test_resolve_invalid_resolution() -> None:
    app = _make_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with _patch_settings():
            resp = await client.post(
                f"/api/v1/alerts/{_ALERT_ID}/resolve",
                json={"resolution": "INVALID_VALUE"},
                headers=_auth("manager"),
            )

    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# GET /api/v1/alerts/{id}/bte-deeplink
# ---------------------------------------------------------------------------


async def test_bte_deeplink_returns_mypeoplenet_url() -> None:
    app = _make_app()
    link_row = MagicMock()
    link_row.bullhorn_id = "BH-12345"
    link_row.pay_period_end = date(2025, 1, 5)

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        result = MagicMock()
        result.fetchone.return_value = link_row
        sess.execute.return_value = result
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.get(f"/api/v1/alerts/{_ALERT_ID}/bte-deeplink", headers=_auth())

    assert resp.status_code == 200
    body = resp.json()
    assert "mypeoplenet.com" in body["url"]
    assert body["assignment_no"] == "BH-12345"
    assert body["week_ending"] == "2025-01-05"


async def test_bte_deeplink_not_found() -> None:
    app = _make_app()

    @asynccontextmanager
    async def _session(_tid: Any):
        sess = AsyncMock()
        result = MagicMock()
        result.fetchone.return_value = None
        sess.execute.return_value = result
        yield sess

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            _patch_settings(),
            patch("src.api.hitl.get_tenant_session", _session),
        ):
            resp = await client.get(f"/api/v1/alerts/{uuid.uuid4()}/bte-deeplink", headers=_auth())

    assert resp.status_code == 404
