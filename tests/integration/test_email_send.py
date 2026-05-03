"""Integration tests for src/email/resend_client.send_email() (Phase 7 — Email Channel).

TDD red phase: src/email/resend_client.py and the email_sends table do not exist yet.
All tests must fail with ImportError or relation-does-not-exist until the
implementation and migration are written.

Behaviour under test:
  - send_email() calls resend.Emails.send on the first call and inserts a row into email_sends
  - A second call with the same (alert_id, template_key) is a no-op (returns None, no second send)
  - A second call with a DIFFERENT template_key sends again (Resend called twice total)

Resend is never called for real — patched via unittest.mock.patch.
"""

from __future__ import annotations

import uuid
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import JSON, bindparam, text

from tests.integration.conftest import admin_session, app_session


# ---------------------------------------------------------------------------
# Engine pool reset — prevents cross-call connection contamination
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
async def _reset_app_engine():
    """Dispose the application pool after each test.

    Without this, asyncpg connections created during the first send_email call
    are returned to the pool and reused in the second call, but the pool's
    internal state can be left inconsistent by the intervening synchronous
    Resend mock call, causing 'another operation is in progress' on SET LOCAL.
    """
    yield
    from src.db.session import _engine  # noqa: PLC0415
    await _engine.dispose()


# ---------------------------------------------------------------------------
# Fake Resend response helper
# ---------------------------------------------------------------------------


def _fake_resend_response(msg_id: str = "re-fake-000000000000"):
    r = MagicMock()
    r.__getitem__ = lambda self, key: msg_id if key == "id" else None
    return r


# ---------------------------------------------------------------------------
# db_ids fixture — tenant + placement + alert, torn down in reverse order
# ---------------------------------------------------------------------------


@pytest.fixture()
async def db_ids():
    tenant_id = uuid.uuid4()
    placement_id = uuid.uuid4()
    alert_id = uuid.uuid4()

    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": str(tenant_id), "name": "Email Test Tenant", "slug": f"email-{tenant_id}"},
        )
        await sess.execute(
            text(
                "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                " VALUES (:id, :tid, :bh, :name)"
            ),
            {
                "id": str(placement_id),
                "tid": str(tenant_id),
                "bh": f"bh-email-{placement_id}",
                "name": "Alice Smith",
            },
        )
        await sess.execute(
            text(
                "INSERT INTO agent_alerts"
                " (id, tenant_id, placement_id, alert_type, pay_period_end, trigger_context)"
                " VALUES (:id, :tid, :pid, :atype, :ppe, :ctx)"
            ).bindparams(bindparam("ctx", type_=JSON())),
            {
                "id": str(alert_id),
                "tid": str(tenant_id),
                "pid": str(placement_id),
                "atype": "group_a2_consecutive_miss",
                "ppe": date(2025, 3, 7),
                "ctx": {"test": True},
            },
        )

    yield {"tenant_id": tenant_id, "placement_id": placement_id, "alert_id": alert_id}

    # Teardown in dependency order: email_sends → agent_alerts → placements → tenants
    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM email_sends WHERE alert_id = :aid"),
            {"aid": str(alert_id)},
        )
        await sess.execute(text("SET LOCAL session_replication_role = replica"))
        await sess.execute(
            text("DELETE FROM agent_alerts WHERE id = :id"),
            {"id": str(alert_id)},
        )
        await sess.execute(
            text("DELETE FROM placements WHERE id = :id"),
            {"id": str(placement_id)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"),
            {"id": str(tenant_id)},
        )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_send_email_inserts_email_sends_row(db_ids) -> None:
    """First call to send_email inserts a row in email_sends with the Resend message ID."""
    from src.email.resend_client import send_email  # noqa: PLC0415

    tenant_id = db_ids["tenant_id"]
    alert_id = db_ids["alert_id"]

    with patch("resend.Emails.send", return_value=_fake_resend_response()) as mock_send:
        returned_id = await send_email(
            tenant_id,
            "recruiter@example.com",
            "Missing Timesheet: Alice Smith",
            "<p>Alice Smith has not submitted timesheets.</p>",
            "Alice Smith has not submitted timesheets.",
            alert_id=alert_id,
            template_key="consecutive_miss_recruiter",
        )

    assert mock_send.call_count == 1
    assert returned_id == "re-fake-000000000000"

    async with app_session(tenant_id) as sess:
        row = await sess.execute(
            text("SELECT resend_message_id FROM email_sends WHERE alert_id = :aid"),
            {"aid": str(alert_id)},
        )
        record = row.fetchone()
        assert record is not None
        assert record[0] == "re-fake-000000000000"


async def test_send_email_idempotent_second_call_is_noop(db_ids) -> None:
    """A second call with the same (alert_id, template_key) must return None and skip Resend."""
    from src.email.resend_client import send_email  # noqa: PLC0415

    tenant_id = db_ids["tenant_id"]
    alert_id = db_ids["alert_id"]

    with patch("resend.Emails.send", return_value=_fake_resend_response()) as mock_send:
        first = await send_email(
            tenant_id,
            "recruiter@example.com",
            "Subject",
            "<p>Body</p>",
            "Body",
            alert_id=alert_id,
            template_key="consecutive_miss_recruiter",
        )
        second = await send_email(
            tenant_id,
            "recruiter@example.com",
            "Subject",
            "<p>Body</p>",
            "Body",
            alert_id=alert_id,
            template_key="consecutive_miss_recruiter",
        )

    assert first == "re-fake-000000000000"
    assert second is None
    # Resend must have been called exactly once — the second call was a no-op
    assert mock_send.call_count == 1


async def test_send_email_different_template_key_sends_again(db_ids) -> None:
    """Two calls with different template_keys for the same alert must both reach Resend."""
    from src.email.resend_client import send_email  # noqa: PLC0415

    tenant_id = db_ids["tenant_id"]
    alert_id = db_ids["alert_id"]

    with patch("resend.Emails.send", return_value=_fake_resend_response()) as mock_send:
        first = await send_email(
            tenant_id,
            "recruiter@example.com",
            "Subject A",
            "<p>Body A</p>",
            "Body A",
            alert_id=alert_id,
            template_key="consecutive_miss_recruiter",
        )
        second = await send_email(
            tenant_id,
            "recruiter@example.com",
            "Subject B",
            "<p>Body B</p>",
            "Body B",
            alert_id=alert_id,
            template_key="consecutive_miss_employee",
        )

    assert first == "re-fake-000000000000"
    assert second == "re-fake-000000000000"
    # Both template_keys are distinct — Resend must have been called twice
    assert mock_send.call_count == 2
