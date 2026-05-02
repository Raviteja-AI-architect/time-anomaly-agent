"""Unit tests for src/bullhorn/auth.py

Spec: Phase 4a — three-step Bullhorn OAuth flow, per-tenant BhSession caching,
refresh-on-401, and per-tenant rest_url isolation.

OAuth 3-step flow (docs/bullhorn-api/README.md §1):
  Step 1: GET authorize → redirect with ?code=<auth_code>
  Step 2: POST token?grant_type=authorization_code → {access_token, refresh_token, expires_in}
  Step 3: GET rest-services/login?access_token=X → {BhRestToken, restUrl}

After a successful flow the module writes encrypted tokens back to the
bullhorn_credentials DB row.

Behaviour under test:
  - Full OAuth flow: all 3 steps, returns BhSession, updates DB row
  - Cache hit within TTL: second call makes zero HTTP requests
  - Expired cache: re-runs step 3 only (access_token still valid)
  - 401 triggers refresh: grant_type=refresh_token → new access_token → re-login
  - Refresh failure → BullhornAuthError raised
  - Per-tenant isolation: two tenants get their own restUrl values in cache

All HTTP is mocked with respx. DB session is a duck-typed mock (same pattern as
test_node_load_alert.py). No real Postgres required.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import respx
import httpx
from cryptography.fernet import Fernet


# ---------------------------------------------------------------------------
# Constants and helpers
# ---------------------------------------------------------------------------

TENANT_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
TENANT_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

_AUTH_URL = "https://auth.bullhornstaffing.com/oauth/authorize"
_TOKEN_URL = "https://auth.bullhornstaffing.com/oauth/token"
_LOGIN_URL = "https://rest.bullhornstaffing.com/rest-services/login"

_TEST_KEK = Fernet.generate_key().decode()


def _encrypt(plain: str) -> str:
    """Encrypt a string using the test KEK so the auth module can decrypt it."""
    f = Fernet(_TEST_KEK.encode())
    return f.encrypt(plain.encode()).decode()


def _make_credentials_row(
    *,
    access_token: str = "access-token-abc",
    refresh_token: str = "refresh-token-xyz",
    expires_at: datetime | None = None,
    rest_url: str = "https://rest91.bullhornstaffing.com/rest-services/1234ABC/",
) -> MagicMock:
    """Return a mock object shaped like a BullhornCredentials ORM row."""
    if expires_at is None:
        # Far future — token not yet expired
        expires_at = datetime.now(tz=timezone.utc) + timedelta(hours=8)

    row = MagicMock()
    row.encrypted_access_token = _encrypt(access_token)
    row.encrypted_refresh_token = _encrypt(refresh_token)
    row.token_expires_at = expires_at
    row.rest_url = rest_url
    return row


def _make_db_session(fetchone_return: Any) -> MagicMock:
    """Return a mock AsyncSession that returns fetchone_return for the first execute."""
    result_mock = MagicMock()
    result_mock.fetchone = MagicMock(return_value=fetchone_return)

    session = MagicMock()
    session.execute = AsyncMock(return_value=result_mock)
    session.commit = AsyncMock(return_value=None)
    return session


def _patch_settings(**kwargs: Any):
    """Patch the settings object used inside src.bullhorn.auth and src.bullhorn.crypto."""
    defaults = {
        "BULLHORN_CREDS_KEK": _TEST_KEK,
        "BULLHORN_CREDS_KEK_PREVIOUS": "",
        "BULLHORN_CLIENT_ID": "test-client-id",
        "BULLHORN_CLIENT_SECRET": "test-client-secret",
        "BULLHORN_API_USER": "svc_user",
        "BULLHORN_API_PASSWORD": "svc_pass",
        "BULLHORN_AUTH_URL": _AUTH_URL,
        "BULLHORN_TOKEN_URL": _TOKEN_URL,
        "BULLHORN_REST_LOGIN_URL": _LOGIN_URL,
    }
    defaults.update(kwargs)
    return defaults


def _apply_settings_patches(monkeypatch: pytest.MonkeyPatch, overrides: dict[str, Any] | None = None) -> None:
    """Patch settings attributes on the live settings singleton for both auth and crypto modules."""
    from src.config.settings import settings as _settings

    values = _patch_settings(**(overrides or {}))
    for attr, val in values.items():
        monkeypatch.setattr(_settings, attr, val, raising=False)


# ---------------------------------------------------------------------------
# Cache-clearing fixture
# Ensures each test starts with a clean in-process BhSession cache so
# cache-hit / cache-miss tests don't bleed into each other.
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clear_bh_session_cache() -> None:
    """Clear the module-level per-tenant BhSession cache before each test."""
    try:
        from src.bullhorn import auth as _auth_mod
        if hasattr(_auth_mod, "_SESSION_CACHE"):
            _auth_mod._SESSION_CACHE.clear()
    except ImportError:
        pass  # Module doesn't exist yet — test will fail at import below


# ---------------------------------------------------------------------------
# Test 1 — full OAuth flow: all 3 steps, returns BhSession, writes DB row
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_bh_session_full_oauth_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the cache is empty, get_bh_session must execute the full 3-step OAuth
    flow, return a BhSession with the correct bh_rest_token and rest_url, and
    call session.execute at least once to persist the new tokens."""
    _apply_settings_patches(monkeypatch)

    creds_row = _make_credentials_row(
        access_token="stored-access-token",
        refresh_token="stored-refresh-token",
        rest_url="https://rest91.bullhornstaffing.com/rest-services/1234ABC/",
    )
    db_session = _make_db_session(fetchone_return=creds_row)

    # Step 1: authorize redirect — returns a 302 with Location containing ?code=
    auth_redirect_url = f"{_AUTH_URL}?code=AUTH_CODE_001"
    respx.get(_AUTH_URL).mock(
        return_value=httpx.Response(
            302,
            headers={"Location": auth_redirect_url},
        )
    )

    # Step 2: token exchange
    respx.post(_TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "new-access-token-001",
                "refresh_token": "new-refresh-token-001",
                "expires_in": 600,
            },
        )
    )

    # Step 3: REST login
    respx.get(_LOGIN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "BhRestToken": "tok123",
                "restUrl": "https://rest91.bullhornstaffing.com/rest-services/1234ABC/",
            },
        )
    )

    from src.bullhorn.auth import get_bh_session

    result = await get_bh_session(TENANT_A, db_session)

    assert result.bh_rest_token == "tok123", (
        f"Expected bh_rest_token='tok123', got {result.bh_rest_token!r}"
    )
    assert "rest91" in result.rest_url, (
        f"Expected rest_url to contain 'rest91', got {result.rest_url!r}"
    )

    # DB session must have been called to persist the updated tokens
    assert db_session.execute.call_count >= 1, (
        "DB session.execute must be called at least once to update the credentials row"
    )


# ---------------------------------------------------------------------------
# Test 2 — cache hit: second call within TTL makes zero extra HTTP requests
# ---------------------------------------------------------------------------


@respx.mock
async def test_token_cache_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    """After the first successful get_bh_session call, a second call within the
    TTL window must return the same BhSession without issuing any HTTP requests."""
    _apply_settings_patches(monkeypatch)

    creds_row = _make_credentials_row()
    db_session = _make_db_session(fetchone_return=creds_row)

    # Allow calls for the first acquisition
    respx.get(_AUTH_URL).mock(
        return_value=httpx.Response(302, headers={"Location": f"{_AUTH_URL}?code=CODE1"})
    )
    respx.post(_TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "at1", "refresh_token": "rt1", "expires_in": 600},
        )
    )
    respx.get(_LOGIN_URL).mock(
        return_value=httpx.Response(
            200, json={"BhRestToken": "cached-token", "restUrl": "https://rest91.example.com/"}
        )
    )

    from src.bullhorn.auth import get_bh_session

    first = await get_bh_session(TENANT_A, db_session)

    # Record how many HTTP calls were made during first acquisition
    calls_after_first = respx.calls.call_count

    # Second call — must use the cache
    second = await get_bh_session(TENANT_A, db_session)

    calls_after_second = respx.calls.call_count

    assert second.bh_rest_token == first.bh_rest_token, (
        "Cache hit must return the same bh_rest_token as the first call"
    )
    assert calls_after_second == calls_after_first, (
        f"Cache hit must make zero extra HTTP calls. "
        f"Calls after first: {calls_after_first}, after second: {calls_after_second}"
    )


# ---------------------------------------------------------------------------
# Test 3 — expired cache: only step 3 (REST login) is re-run
# ---------------------------------------------------------------------------


@respx.mock
async def test_token_cache_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the cached entry's expires_at is in the past, get_bh_session must
    redo the REST login step (step 3) using the stored access_token. It must NOT
    redo the full authorize + token exchange (steps 1+2)."""
    _apply_settings_patches(monkeypatch)

    expired_time = datetime.now(tz=timezone.utc) - timedelta(seconds=30)
    creds_row = _make_credentials_row(
        access_token="still-valid-access-token",
        expires_at=expired_time,
        rest_url="https://rest61.bullhornstaffing.com/rest-services/5678DEF/",
    )
    db_session = _make_db_session(fetchone_return=creds_row)

    # Steps 1 and 2 must NOT be called when access_token is still valid
    auth_route = respx.get(_AUTH_URL).mock(
        return_value=httpx.Response(302, headers={"Location": f"{_AUTH_URL}?code=SHOULD_NOT_USE"})
    )
    token_route = respx.post(_TOKEN_URL).mock(
        return_value=httpx.Response(
            200, json={"access_token": "x", "refresh_token": "y", "expires_in": 600}
        )
    )

    # Step 3 should be called with the stored access_token
    respx.get(_LOGIN_URL).mock(
        return_value=httpx.Response(
            200,
            json={"BhRestToken": "refreshed-rest-token", "restUrl": "https://rest61.example.com/"},
        )
    )

    from src.bullhorn.auth import get_bh_session

    result = await get_bh_session(TENANT_A, db_session)

    assert result.bh_rest_token == "refreshed-rest-token", (
        f"Expected 'refreshed-rest-token', got {result.bh_rest_token!r}"
    )
    assert not auth_route.called, (
        "authorize step (step 1) must NOT be called when the access_token is still valid"
    )
    assert not token_route.called, (
        "token exchange (step 2) must NOT be called when the access_token is still valid"
    )


# ---------------------------------------------------------------------------
# Test 4 — 401 triggers refresh_token flow, returns new BhSession
# ---------------------------------------------------------------------------


@respx.mock
async def test_401_triggers_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    """Calling refresh_token(tenant_id, db) must POST to the token URL with
    grant_type=refresh_token, then redo the REST login, and return a new BhSession."""
    _apply_settings_patches(monkeypatch)

    creds_row = _make_credentials_row(
        access_token="expired-access-token",
        refresh_token="valid-refresh-token",
    )
    db_session = _make_db_session(fetchone_return=creds_row)

    # Refresh token exchange
    respx.post(_TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "new-access-via-refresh",
                "refresh_token": "new-refresh-token",
                "expires_in": 600,
            },
        )
    )

    # REST login with the new access_token
    respx.get(_LOGIN_URL).mock(
        return_value=httpx.Response(
            200,
            json={"BhRestToken": "post-refresh-token", "restUrl": "https://rest91.example.com/"},
        )
    )

    from src.bullhorn.auth import refresh_token

    result = await refresh_token(TENANT_A, db_session)

    assert result.bh_rest_token == "post-refresh-token", (
        f"Expected 'post-refresh-token', got {result.bh_rest_token!r}"
    )

    # Verify refresh POST was called with grant_type=refresh_token
    token_call = respx.calls.last
    assert "refresh_token" in str(token_call.request.url) or "refresh_token" in (
        token_call.request.content.decode() if token_call.request.content else ""
    ), "Token POST must include grant_type=refresh_token"


# ---------------------------------------------------------------------------
# Test 5 — refresh failure (401 on token POST) raises BullhornAuthError
# ---------------------------------------------------------------------------


@respx.mock
async def test_refresh_failure_raises_auth_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the refresh token POST returns a 401, refresh_token must raise BullhornAuthError."""
    _apply_settings_patches(monkeypatch)

    creds_row = _make_credentials_row(refresh_token="bad-refresh-token")
    db_session = _make_db_session(fetchone_return=creds_row)

    # Token endpoint returns 401
    respx.post(_TOKEN_URL).mock(
        return_value=httpx.Response(401, json={"error": "invalid_grant"})
    )

    from src.bullhorn.auth import refresh_token
    from src.bullhorn.exceptions import BullhornAuthError

    with pytest.raises(BullhornAuthError):
        await refresh_token(TENANT_A, db_session)


# ---------------------------------------------------------------------------
# Test 6 — per-tenant isolation: two tenants get distinct rest_url values
# ---------------------------------------------------------------------------


@respx.mock
async def test_per_tenant_rest_url_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two separate tenant_ids must each receive their own restUrl from the cache.
    Tenant A's lookup must not return Tenant B's rest_url and vice versa."""
    _apply_settings_patches(monkeypatch)

    creds_a = _make_credentials_row(
        access_token="access-a",
        refresh_token="refresh-a",
        rest_url="https://rest91.bullhornstaffing.com/rest-services/AAA/",
    )
    creds_b = _make_credentials_row(
        access_token="access-b",
        refresh_token="refresh-b",
        rest_url="https://rest61.bullhornstaffing.com/rest-services/BBB/",
    )

    # Two separate DB sessions — one per tenant
    db_a = _make_db_session(fetchone_return=creds_a)
    db_b = _make_db_session(fetchone_return=creds_b)

    call_count = 0

    def _authorize_side_effect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": f"{_AUTH_URL}?code=CODE_{id(request)}"})

    def _token_side_effect(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200,
            json={"access_token": f"at{call_count}", "refresh_token": f"rt{call_count}", "expires_in": 600},
        )

    login_call_count = 0

    def _login_side_effect(request: httpx.Request) -> httpx.Response:
        nonlocal login_call_count
        login_call_count += 1
        if login_call_count == 1:
            return httpx.Response(
                200,
                json={"BhRestToken": "bh-token-tenant-a", "restUrl": "https://rest91.example.com/rest/AAA/"},
            )
        return httpx.Response(
            200,
            json={"BhRestToken": "bh-token-tenant-b", "restUrl": "https://rest61.example.com/rest/BBB/"},
        )

    respx.get(_AUTH_URL).mock(side_effect=_authorize_side_effect)
    respx.post(_TOKEN_URL).mock(side_effect=_token_side_effect)
    respx.get(_LOGIN_URL).mock(side_effect=_login_side_effect)

    from src.bullhorn.auth import get_bh_session

    session_a = await get_bh_session(TENANT_A, db_a)
    session_b = await get_bh_session(TENANT_B, db_b)

    assert session_a.rest_url != session_b.rest_url, (
        f"Tenant A and Tenant B must have distinct rest_urls. "
        f"Got A={session_a.rest_url!r}, B={session_b.rest_url!r}"
    )
    assert "rest91" in session_a.rest_url or "AAA" in session_a.rest_url, (
        f"Tenant A must get its own rest_url, got {session_a.rest_url!r}"
    )
    assert "rest61" in session_b.rest_url or "BBB" in session_b.rest_url, (
        f"Tenant B must get its own rest_url, got {session_b.rest_url!r}"
    )

    # Second calls must return from cache — no cross-contamination
    session_a2 = await get_bh_session(TENANT_A, db_a)
    session_b2 = await get_bh_session(TENANT_B, db_b)

    assert session_a2.rest_url == session_a.rest_url, (
        "Tenant A's cached rest_url changed between calls"
    )
    assert session_b2.rest_url == session_b.rest_url, (
        "Tenant B's cached rest_url changed between calls"
    )
    assert session_a2.rest_url != session_b2.rest_url, (
        "Cached rest_urls must remain distinct between tenants"
    )


# ---------------------------------------------------------------------------
# Test 7 — BhSession is a dataclass (or at least has the required attributes)
# ---------------------------------------------------------------------------


def test_bh_session_has_required_attributes() -> None:
    """BhSession must expose bh_rest_token and rest_url attributes."""
    from src.bullhorn.auth import BhSession

    session = BhSession(bh_rest_token="tok", rest_url="https://example.com/")

    assert session.bh_rest_token == "tok", (
        f"BhSession.bh_rest_token mismatch: got {session.bh_rest_token!r}"
    )
    assert session.rest_url == "https://example.com/", (
        f"BhSession.rest_url mismatch: got {session.rest_url!r}"
    )
