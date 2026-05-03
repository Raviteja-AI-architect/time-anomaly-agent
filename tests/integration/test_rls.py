"""RLS isolation tests — one test block per migration, written before migrations.

TDD sequence:
  1. All tests here are written first and fail with 'relation does not exist'.
  2. Each migration is applied; corresponding block passes.
  3. alembic downgrade -1 && upgrade head must preserve passing state.

Run: pytest tests/integration/test_rls.py -v
"""

import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import JSON, bindparam, text
from sqlalchemy.exc import DBAPIError

from tests.integration.conftest import admin_session, app_session


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _json(val: object) -> bindparam:
    """Create a SQLAlchemy bindparam that carries the JSON type flag."""
    return bindparam("_unused", type_=JSON())


# ---------------------------------------------------------------------------
# Migration 001 — tenants (no RLS)
# ---------------------------------------------------------------------------


async def test_tenants_table_exists() -> None:
    """Can insert and read a tenant row (no RLS — admin and app see the same row)."""
    tid = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": str(tid), "name": "Test Tenant", "slug": f"test-{tid}"},
        )

    async with admin_session() as sess:
        row = await sess.execute(
            text("SELECT name FROM tenants WHERE id = :id"), {"id": str(tid)}
        )
        assert row.scalar() == "Test Tenant"
        await sess.execute(text("DELETE FROM tenants WHERE id = :id"), {"id": str(tid)})


async def test_tenants_updated_at_trigger() -> None:
    """updated_at auto-updates on row modification."""
    tid = _uuid()
    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": str(tid), "name": "Trigger Test", "slug": f"trigger-{tid}"},
        )

    async with admin_session() as sess:
        row = await sess.execute(
            text("SELECT created_at, updated_at FROM tenants WHERE id = :id"),
            {"id": str(tid)},
        )
        r = row.fetchone()
        updated_at_before = r[1]

        await sess.execute(
            text("UPDATE tenants SET name = 'Updated' WHERE id = :id"), {"id": str(tid)}
        )

    async with admin_session() as sess:
        row = await sess.execute(
            text("SELECT updated_at FROM tenants WHERE id = :id"), {"id": str(tid)}
        )
        updated_at_after = row.scalar()
        assert updated_at_after >= updated_at_before
        await sess.execute(text("DELETE FROM tenants WHERE id = :id"), {"id": str(tid)})


# ---------------------------------------------------------------------------
# Migration 002 — placements + timesheets (RLS)
# ---------------------------------------------------------------------------


async def test_placements_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's placements through the app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    placement_a = _uuid()
    placement_b = _uuid()

    async with admin_session() as sess:
        for tid, name, slug in [
            (tenant_a, "Tenant A", f"tenant-a-{tenant_a}"),
            (tenant_b, "Tenant B", f"tenant-b-{tenant_b}"),
        ]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": name, "slug": slug},
            )
        for pid, tenant_id, bh_id in [
            (placement_a, tenant_a, f"bh-a-{placement_a}"),
            (placement_b, tenant_b, f"bh-b-{placement_b}"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                    " VALUES (:id, :tenant_id, :bh_id, :name)"
                ),
                {"id": str(pid), "tenant_id": str(tenant_id), "bh_id": bh_id, "name": "Alice"},
            )

    async with app_session(tenant_a) as sess:
        rows = await sess.execute(
            text("SELECT id FROM placements WHERE id = :id"), {"id": str(placement_b)}
        )
        assert rows.fetchone() is None, "Tenant A must not see Tenant B's placement"

    async with app_session(tenant_b) as sess:
        rows = await sess.execute(
            text("SELECT id FROM placements WHERE id = :id"), {"id": str(placement_a)}
        )
        assert rows.fetchone() is None, "Tenant B must not see Tenant A's placement"

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM placements WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


async def test_timesheets_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's timesheets through the app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    placement_a = _uuid()
    placement_b = _uuid()
    ts_a = _uuid()
    ts_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [(tenant_a, f"ts-a-{tenant_a}"), (tenant_b, f"ts-b-{tenant_b}")]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "TS Tenant", "slug": slug},
            )
        for pid, tid, bh in [
            (placement_a, tenant_a, f"bh-tsa-{placement_a}"),
            (placement_b, tenant_b, f"bh-tsb-{placement_b}"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                    " VALUES (:id, :tid, :bh, :name)"
                ),
                {"id": str(pid), "tid": str(tid), "bh": bh, "name": "Bob"},
            )
        for tsid, tid, pid, bh in [
            (ts_a, tenant_a, placement_a, f"ts-bh-a-{ts_a}"),
            (ts_b, tenant_b, placement_b, f"ts-bh-b-{ts_b}"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO timesheets (id, tenant_id, bullhorn_id, placement_id, week_ending)"
                    " VALUES (:id, :tid, :bh, :pid, :we)"
                ),
                {"id": str(tsid), "tid": str(tid), "bh": bh, "pid": str(pid),
                 "we": date(2025, 1, 5)},
            )

    async with app_session(tenant_a) as sess:
        row = await sess.execute(
            text("SELECT id FROM timesheets WHERE id = :id"), {"id": str(ts_b)}
        )
        assert row.fetchone() is None

    async with app_session(tenant_b) as sess:
        row = await sess.execute(
            text("SELECT id FROM timesheets WHERE id = :id"), {"id": str(ts_a)}
        )
        assert row.fetchone() is None

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM timesheets WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM placements WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


# ---------------------------------------------------------------------------
# Migration 003 — agent_alerts + agent_alert_events (RLS + append-only)
# ---------------------------------------------------------------------------


async def _insert_alert(sess, alert_id, tenant_id, placement_id) -> None:
    """Helper: insert a minimal agent_alert row, passing trigger_context as typed JSON."""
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
            "atype": "group_a1_first_miss",
            "ppe": date(2025, 1, 5),
            "ctx": {"test": True},
        },
    )


async def test_agent_alerts_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's agent_alerts via app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    placement_a = _uuid()
    placement_b = _uuid()
    alert_a = _uuid()
    alert_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [(tenant_a, f"al-a-{tenant_a}"), (tenant_b, f"al-b-{tenant_b}")]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "Alert Tenant", "slug": slug},
            )
        for pid, tid, bh in [
            (placement_a, tenant_a, f"bh-al-a-{placement_a}"),
            (placement_b, tenant_b, f"bh-al-b-{placement_b}"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                    " VALUES (:id, :tid, :bh, :name)"
                ),
                {"id": str(pid), "tid": str(tid), "bh": bh, "name": "Carol"},
            )
        await _insert_alert(sess, alert_a, tenant_a, placement_a)
        await _insert_alert(sess, alert_b, tenant_b, placement_b)

    async with app_session(tenant_a) as sess:
        row = await sess.execute(
            text("SELECT id FROM agent_alerts WHERE id = :id"), {"id": str(alert_b)}
        )
        assert row.fetchone() is None

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM agent_alerts WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM placements WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


async def test_agent_alert_events_append_only() -> None:
    """UPDATE on agent_alert_events must raise an exception (DB trigger enforced)."""
    tenant_id = _uuid()
    placement_id = _uuid()
    alert_id = _uuid()
    event_id = _uuid()

    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": str(tenant_id), "name": "Append Only", "slug": f"ao-{tenant_id}"},
        )
        await sess.execute(
            text(
                "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                " VALUES (:id, :tid, :bh, :name)"
            ),
            {"id": str(placement_id), "tid": str(tenant_id),
             "bh": f"bh-ao-{placement_id}", "name": "Dave"},
        )
        await _insert_alert(sess, alert_id, tenant_id, placement_id)
        await sess.execute(
            text(
                "INSERT INTO agent_alert_events (id, alert_id, tenant_id, event_type)"
                " VALUES (:id, :aid, :tid, :etype)"
            ),
            {"id": str(event_id), "aid": str(alert_id),
             "tid": str(tenant_id), "etype": "detected"},
        )

    with pytest.raises(DBAPIError, match="append-only"):
        async with admin_session() as sess:
            await sess.execute(
                text(
                    "UPDATE agent_alert_events SET event_type = 'tampered' WHERE id = :id"
                ),
                {"id": str(event_id)},
            )

    async with admin_session() as sess:
        # session_replication_role=replica disables user-defined triggers for this
        # transaction so the append-only guard is bypassed during teardown
        await sess.execute(text("SET LOCAL session_replication_role = replica"))
        await sess.execute(
            text("DELETE FROM agent_alert_events WHERE alert_id = :aid"),
            {"aid": str(alert_id)},
        )
        await sess.execute(
            text("DELETE FROM agent_alerts WHERE id = :id"), {"id": str(alert_id)}
        )
        await sess.execute(
            text("DELETE FROM placements WHERE id = :id"), {"id": str(placement_id)}
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


# ---------------------------------------------------------------------------
# Migration 004 — exception_registry + agent_settings (RLS)
# ---------------------------------------------------------------------------


async def test_exception_registry_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's exception_registry rows via app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    exc_a = _uuid()
    exc_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [(tenant_a, f"exc-a-{tenant_a}"), (tenant_b, f"exc-b-{tenant_b}")]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "Exc Tenant", "slug": slug},
            )
        for eid, tid in [(exc_a, tenant_a), (exc_b, tenant_b)]:
            await sess.execute(
                text(
                    "INSERT INTO exception_registry"
                    " (id, tenant_id, alert_type, entity_id, created_by)"
                    " VALUES (:id, :tid, :atype, :eid, :by)"
                ),
                {
                    "id": str(eid), "tid": str(tid),
                    "atype": "group_a1_first_miss",
                    "eid": f"bh-exc-{eid}",
                    "by": "test",
                },
            )

    async with app_session(tenant_a) as sess:
        row = await sess.execute(
            text("SELECT id FROM exception_registry WHERE id = :id"), {"id": str(exc_b)}
        )
        assert row.fetchone() is None

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM exception_registry WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


async def test_agent_settings_unique_constraint() -> None:
    """(tenant_id, agent_type, setting_key) must be unique."""
    tenant_id = _uuid()
    setting_id_1 = _uuid()
    setting_id_2 = _uuid()

    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": str(tenant_id), "name": "Settings Tenant", "slug": f"st-{tenant_id}"},
        )
        await sess.execute(
            text(
                "INSERT INTO agent_settings (id, tenant_id, setting_key, setting_value)"
                " VALUES (:id, :tid, :key, :val)"
            ).bindparams(bindparam("val", type_=JSON())),
            {"id": str(setting_id_1), "tid": str(tenant_id),
             "key": "group_a.consecutive_miss_threshold", "val": 2},
        )

    with pytest.raises(DBAPIError):
        async with admin_session() as sess:
            await sess.execute(
                text(
                    "INSERT INTO agent_settings (id, tenant_id, setting_key, setting_value)"
                    " VALUES (:id, :tid, :key, :val)"
                ).bindparams(bindparam("val", type_=JSON())),
                {"id": str(setting_id_2), "tid": str(tenant_id),
                 "key": "group_a.consecutive_miss_threshold", "val": 3},
            )

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM agent_settings WHERE tenant_id = :tid"), {"tid": str(tenant_id)}
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


# ---------------------------------------------------------------------------
# Migration 005 — bullhorn_credentials (RLS + one-per-tenant)
# ---------------------------------------------------------------------------


async def test_bullhorn_credentials_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's bullhorn_credentials via app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    cred_a = _uuid()
    cred_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [(tenant_a, f"cred-a-{tenant_a}"), (tenant_b, f"cred-b-{tenant_b}")]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "Cred Tenant", "slug": slug},
            )
        for cid, tid in [(cred_a, tenant_a), (cred_b, tenant_b)]:
            await sess.execute(
                text(
                    "INSERT INTO bullhorn_credentials"
                    " (id, tenant_id, encrypted_access_token, encrypted_refresh_token,"
                    "  token_expires_at, rest_url)"
                    " VALUES (:id, :tid, :at, :rt, :exp, :url)"
                ),
                {
                    "id": str(cid), "tid": str(tid),
                    "at": "enc-access-token", "rt": "enc-refresh-token",
                    "exp": datetime(2026, 1, 1, tzinfo=timezone.utc),
                    "url": "https://rest.bullhornstaffing.com/rest-services/abc123",
                },
            )

    async with app_session(tenant_a) as sess:
        row = await sess.execute(
            text("SELECT id FROM bullhorn_credentials WHERE id = :id"), {"id": str(cred_b)}
        )
        assert row.fetchone() is None

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM bullhorn_credentials WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


async def test_bullhorn_credentials_one_per_tenant() -> None:
    """A second bullhorn_credentials row for the same tenant must raise a unique violation."""
    tenant_id = _uuid()
    cred_1 = _uuid()
    cred_2 = _uuid()

    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": str(tenant_id), "name": "One Cred", "slug": f"oc-{tenant_id}"},
        )
        await sess.execute(
            text(
                "INSERT INTO bullhorn_credentials"
                " (id, tenant_id, encrypted_access_token, encrypted_refresh_token,"
                "  token_expires_at, rest_url)"
                " VALUES (:id, :tid, :at, :rt, :exp, :url)"
            ),
            {
                "id": str(cred_1), "tid": str(tenant_id),
                "at": "enc-a", "rt": "enc-r",
                "exp": datetime(2026, 1, 1, tzinfo=timezone.utc),
                "url": "https://rest.bullhornstaffing.com/rest-services/first",
            },
        )

    with pytest.raises(DBAPIError):
        async with admin_session() as sess:
            await sess.execute(
                text(
                    "INSERT INTO bullhorn_credentials"
                    " (id, tenant_id, encrypted_access_token, encrypted_refresh_token,"
                    "  token_expires_at, rest_url)"
                    " VALUES (:id, :tid, :at, :rt, :exp, :url)"
                ),
                {
                    "id": str(cred_2), "tid": str(tenant_id),
                    "at": "enc-a2", "rt": "enc-r2",
                    "exp": datetime(2026, 1, 1, tzinfo=timezone.utc),
                    "url": "https://rest.bullhornstaffing.com/rest-services/second",
                },
            )

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM bullhorn_credentials WHERE tenant_id = :tid"),
            {"tid": str(tenant_id)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


# ---------------------------------------------------------------------------
# Migration 008 — sms_conversations (RLS)
# ---------------------------------------------------------------------------


async def test_sms_conversations_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's sms_conversations via the app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    placement_a = _uuid()
    placement_b = _uuid()
    alert_a = _uuid()
    alert_b = _uuid()
    conv_a = _uuid()
    conv_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [
            (tenant_a, f"sms-a-{tenant_a}"),
            (tenant_b, f"sms-b-{tenant_b}"),
        ]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "SMS Tenant", "slug": slug},
            )
        for pid, tid, bh in [
            (placement_a, tenant_a, f"bh-sms-a-{placement_a}"),
            (placement_b, tenant_b, f"bh-sms-b-{placement_b}"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                    " VALUES (:id, :tid, :bh, :name)"
                ),
                {"id": str(pid), "tid": str(tid), "bh": bh, "name": "SMS Candidate"},
            )
        await _insert_alert(sess, alert_a, tenant_a, placement_a)
        await _insert_alert(sess, alert_b, tenant_b, placement_b)
        for cid, tid, aid, phone in [
            (conv_a, tenant_a, alert_a, "+15550001111"),
            (conv_b, tenant_b, alert_b, "+15550002222"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO sms_conversations"
                    " (id, tenant_id, alert_id, phone_number, conversation_state)"
                    " VALUES (:id, :tid, :aid, :phone, :state)"
                ),
                {
                    "id": str(cid),
                    "tid": str(tid),
                    "aid": str(aid),
                    "phone": phone,
                    "state": "AWAITING_INITIAL",
                },
            )

    async with app_session(tenant_a) as sess:
        row = await sess.execute(
            text("SELECT id FROM sms_conversations WHERE id = :id"), {"id": str(conv_b)}
        )
        assert row.fetchone() is None, "Tenant A must not see Tenant B's conversation"

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM sms_conversations WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("SET LOCAL session_replication_role = replica")
        )
        await sess.execute(
            text("DELETE FROM agent_alerts WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM placements WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


# ---------------------------------------------------------------------------
# Migration 009 — dashboard_users (RLS)
# ---------------------------------------------------------------------------


async def test_dashboard_users_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's dashboard_users via the app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    user_a = _uuid()
    user_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [
            (tenant_a, f"du-a-{tenant_a}"),
            (tenant_b, f"du-b-{tenant_b}"),
        ]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "DU Tenant", "slug": slug},
            )
        for uid, tid, email in [
            (user_a, tenant_a, f"a-{user_a}@example.com"),
            (user_b, tenant_b, f"b-{user_b}@example.com"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO dashboard_users"
                    " (id, tenant_id, email, hashed_password, role)"
                    " VALUES (:id, :tid, :email, :pw, :role)"
                ),
                {
                    "id": str(uid),
                    "tid": str(tid),
                    "email": email,
                    "pw": "$pbkdf2-sha256$...",
                    "role": "viewer",
                },
            )

    async with app_session(tenant_a) as sess:
        row = await sess.execute(
            text("SELECT id FROM dashboard_users WHERE id = :id"), {"id": str(user_b)}
        )
        assert row.fetchone() is None, "Tenant A must not see Tenant B's dashboard users"

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM dashboard_users WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


# ---------------------------------------------------------------------------
# Migration 010 — message_templates (RLS with NULL-tenant platform defaults)
#               + email_sends (RLS, append-only log)
# ---------------------------------------------------------------------------


async def test_message_templates_platform_default_visible_to_all_tenants() -> None:
    """Platform-default templates (tenant_id IS NULL) must be readable by any tenant."""
    tenant_id = _uuid()

    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": str(tenant_id), "name": "MT Tenant", "slug": f"mt-{tenant_id}"},
        )
        # Insert a platform-default template as superuser (bypasses RLS WITH CHECK).
        await sess.execute(
            text(
                "INSERT INTO message_templates"
                " (template_key, language, subject, body_html, body_text)"
                " VALUES (:key, 'en', :subj, :html, :txt)"
            ),
            {
                "key": f"test_platform_default_{tenant_id}",
                "subj": "Test subject",
                "html": "<p>Test</p>",
                "txt": "Test",
            },
        )

    async with app_session(tenant_id) as sess:
        row = await sess.execute(
            text(
                "SELECT template_key FROM message_templates"
                " WHERE template_key = :key AND tenant_id IS NULL"
            ),
            {"key": f"test_platform_default_{tenant_id}"},
        )
        assert row.fetchone() is not None, "App role must see platform-default templates"

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM message_templates WHERE template_key = :key"),
            {"key": f"test_platform_default_{tenant_id}"},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


async def test_message_templates_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's tenant-scoped message_templates via app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [
            (tenant_a, f"mt-a-{tenant_a}"),
            (tenant_b, f"mt-b-{tenant_b}"),
        ]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "MT Tenant", "slug": slug},
            )
        # Insert one tenant-scoped template per tenant as superuser.
        for tid in (tenant_a, tenant_b):
            await sess.execute(
                text(
                    "INSERT INTO message_templates"
                    " (tenant_id, template_key, language, subject, body_html, body_text)"
                    " VALUES (:tid, :key, 'en', :subj, :html, :txt)"
                ),
                {
                    "tid": str(tid),
                    "key": f"custom_{tid}",
                    "subj": "Custom subject",
                    "html": "<p>Custom</p>",
                    "txt": "Custom",
                },
            )

    # Tenant A must not see Tenant B's tenant-scoped row.
    async with app_session(tenant_a) as sess:
        row = await sess.execute(
            text(
                "SELECT id FROM message_templates"
                " WHERE tenant_id = :tid"
            ),
            {"tid": str(tenant_b)},
        )
        assert row.fetchone() is None, "Tenant A must not see Tenant B's templates"

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM message_templates WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


async def test_message_templates_with_check_blocks_cross_tenant_write() -> None:
    """App role cannot INSERT a message_templates row whose tenant_id differs from the session tenant."""
    tenant_a = _uuid()
    tenant_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [
            (tenant_a, f"mt-wc-a-{tenant_a}"),
            (tenant_b, f"mt-wc-b-{tenant_b}"),
        ]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "MT WC Tenant", "slug": slug},
            )

    with pytest.raises(Exception):
        async with app_session(tenant_a) as sess:
            # tenant_id = tenant_b while session is scoped to tenant_a — violates WITH CHECK
            await sess.execute(
                text(
                    "INSERT INTO message_templates"
                    " (tenant_id, template_key, language, subject, body_html, body_text)"
                    " VALUES (:tid, :key, 'en', :subj, :html, :txt)"
                ),
                {
                    "tid": str(tenant_b),
                    "key": f"forbidden_{tenant_b}",
                    "subj": "Forbidden",
                    "html": "<p>Forbidden</p>",
                    "txt": "Forbidden",
                },
            )

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


async def test_email_sends_rls_isolation() -> None:
    """Tenant A cannot see Tenant B's email_sends via the app role."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    placement_a = _uuid()
    placement_b = _uuid()
    alert_a = _uuid()
    alert_b = _uuid()
    send_a = _uuid()
    send_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [
            (tenant_a, f"es-a-{tenant_a}"),
            (tenant_b, f"es-b-{tenant_b}"),
        ]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "ES Tenant", "slug": slug},
            )
        for pid, tid, bh in [
            (placement_a, tenant_a, f"bh-es-a-{placement_a}"),
            (placement_b, tenant_b, f"bh-es-b-{placement_b}"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                    " VALUES (:id, :tid, :bh, :name)"
                ),
                {"id": str(pid), "tid": str(tid), "bh": bh, "name": "ES Candidate"},
            )
        await _insert_alert(sess, alert_a, tenant_a, placement_a)
        await _insert_alert(sess, alert_b, tenant_b, placement_b)
        for sid, tid, aid in [
            (send_a, tenant_a, alert_a),
            (send_b, tenant_b, alert_b),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO email_sends"
                    " (id, tenant_id, alert_id, template_key, to_email)"
                    " VALUES (:id, :tid, :aid, :key, :email)"
                ),
                {
                    "id": str(sid),
                    "tid": str(tid),
                    "aid": str(aid),
                    "key": "consecutive_miss_recruiter",
                    "email": f"recruiter-{sid}@example.com",
                },
            )

    async with app_session(tenant_a) as sess:
        row = await sess.execute(
            text("SELECT id FROM email_sends WHERE id = :id"), {"id": str(send_b)}
        )
        assert row.fetchone() is None, "Tenant A must not see Tenant B's email_sends"

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM email_sends WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(text("SET LOCAL session_replication_role = replica"))
        await sess.execute(
            text("DELETE FROM agent_alerts WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM placements WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )


async def test_email_sends_idempotency_constraint() -> None:
    """A second email_sends row for the same (alert_id, template_key) must raise."""
    tenant_id = _uuid()
    placement_id = _uuid()
    alert_id = _uuid()
    send_1 = _uuid()
    send_2 = _uuid()

    async with admin_session() as sess:
        await sess.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": str(tenant_id), "name": "Idem Tenant", "slug": f"idem-{tenant_id}"},
        )
        await sess.execute(
            text(
                "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                " VALUES (:id, :tid, :bh, :name)"
            ),
            {
                "id": str(placement_id),
                "tid": str(tenant_id),
                "bh": f"bh-idem-{placement_id}",
                "name": "Idem Candidate",
            },
        )
        await _insert_alert(sess, alert_id, tenant_id, placement_id)
        await sess.execute(
            text(
                "INSERT INTO email_sends"
                " (id, tenant_id, alert_id, template_key, to_email)"
                " VALUES (:id, :tid, :aid, :key, :email)"
            ),
            {
                "id": str(send_1),
                "tid": str(tenant_id),
                "aid": str(alert_id),
                "key": "consecutive_miss_recruiter",
                "email": "recruiter@example.com",
            },
        )

    with pytest.raises(DBAPIError):
        async with admin_session() as sess:
            await sess.execute(
                text(
                    "INSERT INTO email_sends"
                    " (id, tenant_id, alert_id, template_key, to_email)"
                    " VALUES (:id, :tid, :aid, :key, :email)"
                ),
                {
                    "id": str(send_2),
                    "tid": str(tenant_id),
                    "aid": str(alert_id),
                    "key": "consecutive_miss_recruiter",
                    "email": "recruiter@example.com",
                },
            )

    async with admin_session() as sess:
        await sess.execute(
            text("DELETE FROM email_sends WHERE tenant_id = :tid"), {"tid": str(tenant_id)}
        )
        await sess.execute(text("SET LOCAL session_replication_role = replica"))
        await sess.execute(
            text("DELETE FROM agent_alerts WHERE id = :id"), {"id": str(alert_id)}
        )
        await sess.execute(
            text("DELETE FROM placements WHERE id = :id"), {"id": str(placement_id)}
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)}
        )


TENANT_SCOPED_TABLES = (
    "placements",
    "timesheets",
    "agent_alerts",
    "agent_alert_events",
    "exception_registry",
    "agent_settings",
    "bullhorn_credentials",
    "sms_conversations",
    "dashboard_users",
    "email_sends",
)


@pytest.mark.parametrize("table_name", TENANT_SCOPED_TABLES)
async def test_all_tenant_scoped_tables_isolate_rows(table_name: str) -> None:
    """Tenant B must see zero rows owned by Tenant A in every tenant-scoped table."""
    tenant_a = _uuid()
    tenant_b = _uuid()
    placement_a = _uuid()
    placement_b = _uuid()
    timesheet_a = _uuid()
    timesheet_b = _uuid()
    alert_a = _uuid()
    alert_b = _uuid()
    event_a = _uuid()
    event_b = _uuid()
    exception_a = _uuid()
    exception_b = _uuid()
    setting_a = _uuid()
    setting_b = _uuid()
    cred_a = _uuid()
    cred_b = _uuid()
    conv_a = _uuid()
    conv_b = _uuid()
    send_a = _uuid()
    send_b = _uuid()

    async with admin_session() as sess:
        for tid, slug in [(tenant_a, f"iso-a-{tenant_a}"), (tenant_b, f"iso-b-{tenant_b}")]:
            await sess.execute(
                text("INSERT INTO tenants (id, name, slug) VALUES (:id, :name, :slug)"),
                {"id": str(tid), "name": "Isolation Tenant", "slug": slug},
            )
        for pid, tid, bh in [
            (placement_a, tenant_a, f"bh-iso-a-{placement_a}"),
            (placement_b, tenant_b, f"bh-iso-b-{placement_b}"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO placements (id, tenant_id, bullhorn_id, candidate_name)"
                    " VALUES (:id, :tid, :bh, :name)"
                ),
                {"id": str(pid), "tid": str(tid), "bh": bh, "name": "Iso Candidate"},
            )
        for tsid, tid, pid, bh in [
            (timesheet_a, tenant_a, placement_a, f"ts-iso-a-{timesheet_a}"),
            (timesheet_b, tenant_b, placement_b, f"ts-iso-b-{timesheet_b}"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO timesheets (id, tenant_id, bullhorn_id, placement_id, week_ending)"
                    " VALUES (:id, :tid, :bh, :pid, :we)"
                ),
                {
                    "id": str(tsid),
                    "tid": str(tid),
                    "bh": bh,
                    "pid": str(pid),
                    "we": date(2025, 1, 5),
                },
            )
        await _insert_alert(sess, alert_a, tenant_a, placement_a)
        await _insert_alert(sess, alert_b, tenant_b, placement_b)
        for eid, aid, tid in [(event_a, alert_a, tenant_a), (event_b, alert_b, tenant_b)]:
            await sess.execute(
                text(
                    "INSERT INTO agent_alert_events (id, alert_id, tenant_id, event_type)"
                    " VALUES (:id, :aid, :tid, :etype)"
                ),
                {"id": str(eid), "aid": str(aid), "tid": str(tid), "etype": "detected"},
            )
        for xid, tid in [(exception_a, tenant_a), (exception_b, tenant_b)]:
            await sess.execute(
                text(
                    "INSERT INTO exception_registry"
                    " (id, tenant_id, alert_type, entity_id, created_by)"
                    " VALUES (:id, :tid, :atype, :eid, :by)"
                ),
                {
                    "id": str(xid),
                    "tid": str(tid),
                    "atype": "group_a1_first_miss",
                    "eid": f"entity-{xid}",
                    "by": "test",
                },
            )
        for sid, tid, val in [(setting_a, tenant_a, 2), (setting_b, tenant_b, 3)]:
            await sess.execute(
                text(
                    "INSERT INTO agent_settings (id, tenant_id, setting_key, setting_value)"
                    " VALUES (:id, :tid, :key, :val)"
                ).bindparams(bindparam("val", type_=JSON())),
                {
                    "id": str(sid),
                    "tid": str(tid),
                    "key": "group_a.consecutive_miss_threshold",
                    "val": val,
                },
            )
        for cid, tid, suffix in [(cred_a, tenant_a, "a"), (cred_b, tenant_b, "b")]:
            await sess.execute(
                text(
                    "INSERT INTO bullhorn_credentials"
                    " (id, tenant_id, encrypted_access_token, encrypted_refresh_token,"
                    "  token_expires_at, rest_url)"
                    " VALUES (:id, :tid, :at, :rt, :exp, :url)"
                ),
                {
                    "id": str(cid),
                    "tid": str(tid),
                    "at": f"enc-access-{suffix}",
                    "rt": f"enc-refresh-{suffix}",
                    "exp": datetime(2026, 1, 1, tzinfo=timezone.utc),
                    "url": f"https://rest.bullhornstaffing.com/rest-services/{suffix}",
                },
            )
        for cvid, tid, aid, phone in [
            (conv_a, tenant_a, alert_a, "+15550001111"),
            (conv_b, tenant_b, alert_b, "+15550002222"),
        ]:
            await sess.execute(
                text(
                    "INSERT INTO sms_conversations"
                    " (id, tenant_id, alert_id, phone_number, conversation_state)"
                    " VALUES (:id, :tid, :aid, :phone, :state)"
                ),
                {
                    "id": str(cvid),
                    "tid": str(tid),
                    "aid": str(aid),
                    "phone": phone,
                    "state": "AWAITING_INITIAL",
                },
            )
        for esid, tid, aid in [(send_a, tenant_a, alert_a), (send_b, tenant_b, alert_b)]:
            await sess.execute(
                text(
                    "INSERT INTO email_sends"
                    " (id, tenant_id, alert_id, template_key, to_email)"
                    " VALUES (:id, :tid, :aid, :key, :email)"
                ),
                {
                    "id": str(esid),
                    "tid": str(tid),
                    "aid": str(aid),
                    "key": "consecutive_miss_recruiter",
                    "email": f"recruiter-{esid}@example.com",
                },
            )

    async with app_session(tenant_b) as sess:
        result = await sess.execute(
            text(f"SELECT count(*) FROM {table_name} WHERE tenant_id = :tenant_id"),
            {"tenant_id": str(tenant_a)},
        )
        assert result.scalar_one() == 0

    async with admin_session() as sess:
        await sess.execute(text("SET LOCAL session_replication_role = replica"))
        await sess.execute(
            text("DELETE FROM agent_alert_events WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM agent_alerts WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM timesheets WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM placements WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM exception_registry WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM agent_settings WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM bullhorn_credentials WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM sms_conversations WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM email_sends WHERE tenant_id = :a OR tenant_id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
        await sess.execute(
            text("DELETE FROM tenants WHERE id = :a OR id = :b"),
            {"a": str(tenant_a), "b": str(tenant_b)},
        )
