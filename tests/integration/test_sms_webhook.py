"""Integration tests for POST /api/v1/sms/inbound.

FastAPI app is constructed in-process.  DB session and handle_inbound_reply
are mocked — no real DB or Twilio calls are made.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from twilio.request_validator import RequestValidator

from src.sms.conversation import NextAction
from src.sms.webhook import router

pytestmark = pytest.mark.asyncio

_FAKE_AUTH_TOKEN = "fake_auth_token_for_tests_only"
_TENANT_ID = uuid.uuid4()
_CONV_ID = uuid.uuid4()

_FORM_PARAMS: dict[str, str] = {
    "From": "+15551234567",
    "To": "+15559876543",
    "Body": "1",
    "AccountSid": "ACtest123",
    "MessageSid": "SMtest123",
    "NumMedia": "0",
}


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


def _sign(url: str, params: dict[str, str]) -> str:
    return RequestValidator(_FAKE_AUTH_TOKEN).compute_signature(url, params)


def _url(tenant_id: uuid.UUID) -> str:
    return f"http://test/api/v1/sms/inbound?tenant_id={tenant_id}"


@asynccontextmanager
async def _null_session(_tid):
    yield AsyncMock()


async def test_invalid_signature_returns_403() -> None:
    app = _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with patch("src.sms.webhook.settings") as s:
            s.TWILIO_AUTH_TOKEN = _FAKE_AUTH_TOKEN
            resp = await client.post(
                f"/api/v1/sms/inbound?tenant_id={_TENANT_ID}",
                data=_FORM_PARAMS,
                headers={"X-Twilio-Signature": "bad_signature_value"},
            )
    assert resp.status_code == 403


async def test_missing_signature_returns_403() -> None:
    app = _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with patch("src.sms.webhook.settings") as s:
            s.TWILIO_AUTH_TOKEN = _FAKE_AUTH_TOKEN
            resp = await client.post(
                f"/api/v1/sms/inbound?tenant_id={_TENANT_ID}",
                data=_FORM_PARAMS,
                # no X-Twilio-Signature header
            )
    assert resp.status_code == 403


async def test_valid_signature_no_active_conversation_returns_204() -> None:
    app = _make_app()
    url = _url(_TENANT_ID)
    sig = _sign(url, _FORM_PARAMS)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with patch("src.sms.webhook.settings") as s:
            s.TWILIO_AUTH_TOKEN = _FAKE_AUTH_TOKEN
            with patch("src.sms.webhook.get_tenant_session") as mock_cm:
                @asynccontextmanager
                async def _session(_tid):
                    sess = AsyncMock()
                    result = MagicMock()
                    result.fetchone.return_value = None  # no active conversation
                    sess.execute.return_value = result
                    yield sess

                mock_cm.side_effect = _session
                resp = await client.post(
                    f"/api/v1/sms/inbound?tenant_id={_TENANT_ID}",
                    data=_FORM_PARAMS,
                    headers={"X-Twilio-Signature": sig},
                )

    assert resp.status_code == 204


async def test_valid_signature_active_conv_clarification_returns_twiml() -> None:
    """Active conversation that needs a clarification SMS → 200 + XML."""
    app = _make_app()
    url = _url(_TENANT_ID)
    sig = _sign(url, _FORM_PARAMS)

    mock_row = MagicMock()
    mock_row.id = _CONV_ID

    clarification_action = NextAction(
        reply_sms="Sorry, please reply 1, 2, 3, or 4.",
        new_conversation_state="AWAITING_INITIAL",
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            patch("src.sms.webhook.settings") as s,
            patch("src.sms.webhook.handle_inbound_reply", AsyncMock(return_value=clarification_action)),
        ):
            s.TWILIO_AUTH_TOKEN = _FAKE_AUTH_TOKEN
            with patch("src.sms.webhook.get_tenant_session") as mock_cm:
                @asynccontextmanager
                async def _session(_tid):
                    sess = AsyncMock()
                    result = MagicMock()
                    result.fetchone.return_value = mock_row
                    sess.execute.return_value = result
                    yield sess

                mock_cm.side_effect = _session
                resp = await client.post(
                    f"/api/v1/sms/inbound?tenant_id={_TENANT_ID}",
                    data=_FORM_PARAMS,
                    headers={"X-Twilio-Signature": sig},
                )

    assert resp.status_code == 200
    assert "xml" in resp.headers.get("content-type", "").lower()
    assert "Message" in resp.text or "message" in resp.text.lower()


async def test_valid_signature_resume_action_returns_204() -> None:
    """Active conversation, resume_graph=True (no reply SMS needed) → 204."""
    app = _make_app()
    url = _url(_TENANT_ID)
    sig = _sign(url, _FORM_PARAMS)

    mock_row = MagicMock()
    mock_row.id = _CONV_ID

    resume_action = NextAction(resume_graph=True, reply_choice="1", new_conversation_state="COMPLETED")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            patch("src.sms.webhook.settings") as s,
            patch("src.sms.webhook.handle_inbound_reply", AsyncMock(return_value=resume_action)),
        ):
            s.TWILIO_AUTH_TOKEN = _FAKE_AUTH_TOKEN
            with patch("src.sms.webhook.get_tenant_session") as mock_cm:
                @asynccontextmanager
                async def _session(_tid):
                    sess = AsyncMock()
                    result = MagicMock()
                    result.fetchone.return_value = mock_row
                    sess.execute.return_value = result
                    yield sess

                mock_cm.side_effect = _session
                resp = await client.post(
                    f"/api/v1/sms/inbound?tenant_id={_TENANT_ID}",
                    data=_FORM_PARAMS,
                    headers={"X-Twilio-Signature": sig},
                )

    assert resp.status_code == 204
