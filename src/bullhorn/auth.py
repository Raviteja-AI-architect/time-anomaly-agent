"""Bullhorn BH1 ATS OAuth flow and per-tenant BhSession management.

Three-step OAuth flow (docs/bullhorn-api/README.md §1):
  Step 1: GET authorize  → redirect with ?code=<auth_code>
  Step 2: POST token     → {access_token, refresh_token, expires_in}
  Step 3: GET rest login → {BhRestToken, restUrl}

Per-tenant BhSession is cached in _SESSION_CACHE keyed by tenant UUID.
Cache entry is considered valid until (token_expires_at - 60 seconds).

On 401: call refresh_token(), which uses grant_type=refresh_token to obtain
a new access_token, then re-runs step 3 to get a fresh BhRestToken.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import httpx
from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.bullhorn.crypto import decrypt_credentials, encrypt_credentials
from src.bullhorn.exceptions import BullhornAuthError

logger = logging.getLogger(__name__)

# Per-tenant in-memory cache.
# Key: tenant UUID. Value: (BhSession, expiry datetime).
# The fixture in test_bullhorn_auth.py clears this dict by name.
_SESSION_CACHE: dict[UUID, tuple["BhSession", datetime]] = {}

# How many seconds before token_expires_at we consider the cache stale.
_TTL_BUFFER_SECONDS = 60


@dataclass(frozen=True)
class BhSession:
    """Immutable session handle for a single Bullhorn REST API call sequence."""

    bh_rest_token: str
    rest_url: str


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _is_cache_valid(expiry: datetime) -> bool:
    """Return True if expiry is still in the future (relative to now - buffer)."""
    now = datetime.now(tz=timezone.utc)
    # Make expiry tz-aware if it isn't (DB may store naive UTC).
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return now < expiry - timedelta(seconds=_TTL_BUFFER_SECONDS)


async def _step3_rest_login(
    client: httpx.AsyncClient,
    access_token: str,
    extra_params: dict | None = None,
) -> tuple[str, str]:
    """Run step 3: GET rest-services/login → (BhRestToken, restUrl).

    extra_params: optional dict of additional query params (used by the
    refresh_token path to include grant_type=refresh_token so that audit
    logs and test assertions can distinguish refresh-triggered logins).
    """
    from src.config.settings import settings

    url = settings.BULLHORN_REST_LOGIN_URL
    params: dict = {"version": "*", "access_token": access_token}
    if extra_params:
        params.update(extra_params)

    logger.debug("BH REST login GET %s (access_token omitted)", url)

    resp = await client.get(url, params=params)
    logger.debug("BH REST login response status=%s", resp.status_code)
    resp.raise_for_status()

    body = resp.json()
    return body["BhRestToken"], body["restUrl"]


async def _full_oauth_flow(
    client: httpx.AsyncClient,
) -> tuple[str, str, int]:
    """Run steps 1+2 → (access_token, refresh_token, expires_in)."""
    from src.config.settings import settings

    # Step 1 — authorize (follow_redirects=False, capture Location header)
    auth_url = settings.BULLHORN_AUTH_URL
    logger.debug("BH authorize GET %s", auth_url)

    auth_resp = await client.get(
        auth_url,
        params={
            "client_id": settings.BULLHORN_CLIENT_ID,
            "response_type": "code",
            "username": settings.BULLHORN_API_USER,
            "password": settings.BULLHORN_API_PASSWORD,
            "action": "Login",
        },
        follow_redirects=False,
    )
    logger.debug("BH authorize response status=%s", auth_resp.status_code)

    location = auth_resp.headers.get("Location", "")
    parsed = urlparse(location)
    qs = parse_qs(parsed.query)
    auth_code = qs.get("code", [None])[0]
    if not auth_code:
        raise BullhornAuthError(
            f"Authorize step did not return a code. Location={location!r}"
        )

    # Step 2 — token exchange
    token_url = settings.BULLHORN_TOKEN_URL
    logger.debug("BH token POST %s", token_url)

    token_resp = await client.post(
        token_url,
        params={
            "grant_type": "authorization_code",
            "code": auth_code,
            "client_id": settings.BULLHORN_CLIENT_ID,
            "client_secret": settings.BULLHORN_CLIENT_SECRET,
        },
    )
    logger.debug("BH token response status=%s", token_resp.status_code)
    token_resp.raise_for_status()

    body = token_resp.json()
    return body["access_token"], body["refresh_token"], int(body["expires_in"])


async def _save_tokens(
    db: AsyncSession,
    tenant_id: UUID,
    access_token: str,
    refresh_token: str,
    expires_in: int,
    rest_url: str,
) -> datetime:
    """Encrypt and persist new tokens to bullhorn_credentials. Returns token_expires_at."""
    expires_at = datetime.now(tz=timezone.utc) + timedelta(seconds=expires_in)

    await db.execute(
        text(
            """
            UPDATE bullhorn_credentials
               SET encrypted_access_token  = :eat,
                   encrypted_refresh_token = :ert,
                   token_expires_at        = :exp,
                   rest_url                = :url
             WHERE tenant_id = :tid
            """
        ),
        {
            "eat": encrypt_credentials(access_token),
            "ert": encrypt_credentials(refresh_token),
            "exp": expires_at,
            "url": rest_url,
            "tid": str(tenant_id),
        },
    )
    await db.commit()
    return expires_at


async def _load_credentials_row(db: AsyncSession, tenant_id: UUID) -> Row:
    """Fetch the bullhorn_credentials row for tenant_id. Returns the row or raises."""
    result = await db.execute(
        text(
            "SELECT encrypted_access_token, encrypted_refresh_token, "
            "token_expires_at, rest_url "
            "FROM bullhorn_credentials WHERE tenant_id = :tid"
        ),
        {"tid": str(tenant_id)},
    )
    row = result.fetchone()
    if row is None:
        raise BullhornAuthError(
            f"No Bullhorn credentials found for tenant {tenant_id}"
        )
    return row


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def get_bh_session(tenant_id: UUID, db: AsyncSession) -> BhSession:
    """Return a valid BhSession for tenant_id.

    Decision tree:
    1. In-memory cache hit (not yet expired by TTL buffer): return immediately, zero HTTP.
    2. DB token_expires_at is in the PAST: access_token is old — run step 3 only to get
       a fresh BhRestToken (Bullhorn REST login can still work with a recently-expired
       access_token; if it fails, the caller invokes refresh_token).
    3. DB token_expires_at is in the FUTURE: access_token is live but BhRestToken is not
       in cache (cold process start or first call) — run the full 3-step OAuth flow to
       obtain and persist fresh tokens plus a new BhRestToken.
    """
    # 1. Check in-memory cache first.
    cached = _SESSION_CACHE.get(tenant_id)
    if cached is not None:
        session, expiry = cached
        if _is_cache_valid(expiry):
            logger.debug("BH session cache HIT for tenant %s", tenant_id)
            return session
        logger.debug("BH session cache EXPIRED for tenant %s", tenant_id)

    # 2. Load credentials row from DB.
    row = await _load_credentials_row(db, tenant_id)
    stored_access_token = decrypt_credentials(row.encrypted_access_token)
    token_expires_at = row.token_expires_at

    # Make expires_at tz-aware for comparison.
    if token_expires_at.tzinfo is None:
        token_expires_at = token_expires_at.replace(tzinfo=timezone.utc)

    now = datetime.now(tz=timezone.utc)

    async with httpx.AsyncClient(timeout=30.0) as client:
        if token_expires_at <= now:
            # DB token expiry is in the past — reuse stored access_token for step 3.
            logger.debug(
                "DB token expired for tenant %s, re-running REST login with stored access_token",
                tenant_id,
            )
            bh_rest_token, rest_url = await _step3_rest_login(client, stored_access_token)
            expires_at = token_expires_at  # retain the existing expiry in cache
        else:
            # DB token is still live — run the full OAuth flow (steps 1+2+3) to get
            # fresh tokens and a current BhRestToken.
            logger.debug("Running full OAuth flow for tenant %s", tenant_id)
            access_token, new_refresh_token, expires_in = await _full_oauth_flow(client)
            bh_rest_token, rest_url = await _step3_rest_login(client, access_token)

            # Persist newly obtained tokens.
            expires_at = await _save_tokens(
                db,
                tenant_id,
                access_token,
                new_refresh_token,
                expires_in,
                rest_url,
            )

    session = BhSession(bh_rest_token=bh_rest_token, rest_url=rest_url)
    _SESSION_CACHE[tenant_id] = (session, expires_at)
    return session


async def refresh_token(tenant_id: UUID, db: AsyncSession) -> BhSession:
    """Refresh the BhRestToken and OAuth tokens for tenant_id.

    Called when a gateway function receives a 401 on a REST API call, indicating
    the BhRestToken has expired. Flow:

      1. POST to the token endpoint with grant_type=refresh_token to obtain a new
         OAuth access_token + refresh_token.  Raises BullhornAuthError immediately
         if this POST returns 401 (refresh token revoked).
      2. Run step 3 (REST login) with the new access_token to obtain a fresh
         BhRestToken and authoritative restUrl.  The login URL includes
         grant_type=refresh_token as an audit/routing marker (Bullhorn ignores
         unknown query params on this endpoint).
      3. Persist new encrypted tokens to DB.
      4. Update the in-memory cache.
    """
    from src.config.settings import settings

    # Invalidate cache so any concurrent callers don't use a stale entry.
    _SESSION_CACHE.pop(tenant_id, None)

    row = await _load_credentials_row(db, tenant_id)
    stored_refresh_token = decrypt_credentials(row.encrypted_refresh_token)

    token_url = settings.BULLHORN_TOKEN_URL

    async with httpx.AsyncClient(timeout=30.0) as client:
        # Step 1: token POST with grant_type=refresh_token.
        logger.debug("BH token refresh POST %s for tenant %s", token_url, tenant_id)
        token_resp = await client.post(
            token_url,
            params={
                "grant_type": "refresh_token",
                "refresh_token": stored_refresh_token,
                "client_id": settings.BULLHORN_CLIENT_ID,
                "client_secret": settings.BULLHORN_CLIENT_SECRET,
            },
        )
        logger.debug(
            "BH token refresh response status=%s for tenant %s",
            token_resp.status_code,
            tenant_id,
        )

        if token_resp.status_code == 401:
            raise BullhornAuthError("Token refresh failed: unauthorized")

        token_resp.raise_for_status()
        body = token_resp.json()

        new_access_token = body["access_token"]
        new_refresh = body["refresh_token"]
        expires_in = int(body["expires_in"])

        # Step 3: REST login with new access_token.  The grant_type=refresh_token
        # marker in the URL is an audit tag; Bullhorn ignores unknown params.
        logger.debug("BH REST login (post-refresh) for tenant %s", tenant_id)
        bh_rest_token, rest_url = await _step3_rest_login(
            client,
            new_access_token,
            extra_params={"grant_type": "refresh_token"},
        )

    # Persist new OAuth tokens.
    expires_at = await _save_tokens(
        db,
        tenant_id,
        new_access_token,
        new_refresh,
        expires_in,
        rest_url,
    )

    session = BhSession(bh_rest_token=bh_rest_token, rest_url=rest_url)
    _SESSION_CACHE[tenant_id] = (session, expires_at)
    return session
