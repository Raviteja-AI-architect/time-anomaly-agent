#!/usr/bin/env python3
"""Bullhorn sandbox smoke test — verifies auth + read/write paths against a real BH1 instance.

Usage
-----
    ENVIRONMENT=sandbox \\
    BULLHORN_SANDBOX_CLIENT_ID=... \\
    BULLHORN_SANDBOX_CLIENT_SECRET=... \\
    BULLHORN_SANDBOX_API_USER=... \\
    BULLHORN_SANDBOX_API_PASSWORD=... \\
    BULLHORN_SANDBOX_CANARY_PLACEMENT_ID=123456 \\
    python scripts/smoke_test_bullhorn_sandbox.py

Safety guard: this script refuses to run unless ENVIRONMENT is 'staging' or 'sandbox'.
It NEVER runs against production credentials. Do not add it to any CI pipeline.

What it tests
-------------
1. BH1 OAuth flow (auth code → tokens).
2. REST login (get BhRestToken + rest_url).
3. GET /entity/Placement/{id} — reads the canary placement.
4. PUT /entity/Placement/{id} — appends a smoke-test note to customText1.
5. Verifies the write round-trips correctly.
"""

from __future__ import annotations

import os
import sys
import textwrap
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Safety guard
# ---------------------------------------------------------------------------

_ENV = os.getenv("ENVIRONMENT", "").lower()
if _ENV not in ("staging", "sandbox"):
    print(
        f"ERROR: ENVIRONMENT={_ENV!r}. This script only runs in staging or sandbox.",
        file=sys.stderr,
    )
    sys.exit(1)

# ---------------------------------------------------------------------------
# Required env vars
# ---------------------------------------------------------------------------

_REQUIRED = [
    "BULLHORN_SANDBOX_CLIENT_ID",
    "BULLHORN_SANDBOX_CLIENT_SECRET",
    "BULLHORN_SANDBOX_API_USER",
    "BULLHORN_SANDBOX_API_PASSWORD",
    "BULLHORN_SANDBOX_CANARY_PLACEMENT_ID",
]

_missing = [v for v in _REQUIRED if not os.getenv(v)]
if _missing:
    print(f"ERROR: Missing required env vars: {', '.join(_missing)}", file=sys.stderr)
    sys.exit(1)

CLIENT_ID = os.environ["BULLHORN_SANDBOX_CLIENT_ID"]
CLIENT_SECRET = os.environ["BULLHORN_SANDBOX_CLIENT_SECRET"]
API_USER = os.environ["BULLHORN_SANDBOX_API_USER"]
API_PASSWORD = os.environ["BULLHORN_SANDBOX_API_PASSWORD"]
CANARY_PLACEMENT_ID = os.environ["BULLHORN_SANDBOX_CANARY_PLACEMENT_ID"]

BH_AUTH_URL = os.getenv(
    "BULLHORN_SANDBOX_AUTH_URL",
    "https://auth.bullhornstaffing.com/oauth/authorize",
)
BH_TOKEN_URL = os.getenv(
    "BULLHORN_SANDBOX_TOKEN_URL",
    "https://auth.bullhornstaffing.com/oauth/token",
)
BH_REST_LOGIN_URL = os.getenv(
    "BULLHORN_SANDBOX_REST_LOGIN_URL",
    "https://rest.bullhornstaffing.com/rest-services/login",
)

# ---------------------------------------------------------------------------
# Main smoke test
# ---------------------------------------------------------------------------

import httpx  # noqa: E402 (after guard)


def _step(label: str) -> None:
    print(f"\n{'='*60}")
    print(f"  {label}")
    print("="*60)


def _ok(msg: str) -> None:
    print(f"  ✓  {msg}")


def _fail(msg: str) -> None:
    print(f"  ✗  {msg}", file=sys.stderr)
    sys.exit(1)


def smoke_test() -> None:
    print(textwrap.dedent(f"""
    Time Anomaly Agent — Bullhorn Sandbox Smoke Test
    ENVIRONMENT : {_ENV}
    Canary ID   : {CANARY_PLACEMENT_ID}
    Started     : {datetime.now(timezone.utc).isoformat()}
    """).strip())

    client = httpx.Client(timeout=30, follow_redirects=True)

    # ------------------------------------------------------------------
    # Step 1: Obtain auth code via password grant
    # ------------------------------------------------------------------
    _step("Step 1: OAuth auth-code (password grant)")

    auth_resp = client.get(
        BH_AUTH_URL,
        params={
            "client_id": CLIENT_ID,
            "response_type": "code",
            "action": "Login",
            "username": API_USER,
            "password": API_PASSWORD,
        },
    )

    if auth_resp.status_code not in (200, 302) and "code=" not in str(auth_resp.url):
        _fail(f"Auth endpoint returned {auth_resp.status_code}: {auth_resp.text[:200]}")

    code: str | None = None
    for resp in [auth_resp] + list(auth_resp.history):
        url = str(resp.url)
        if "code=" in url:
            code = url.split("code=")[1].split("&")[0]
            break

    if not code:
        _fail(f"No auth code found in redirect chain. Final URL: {auth_resp.url}")

    _ok(f"Auth code obtained: {code[:12]}...")

    # ------------------------------------------------------------------
    # Step 2: Exchange code for tokens
    # ------------------------------------------------------------------
    _step("Step 2: Token exchange")

    token_resp = client.post(
        BH_TOKEN_URL,
        params={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
    )
    if token_resp.status_code != 200:
        _fail(f"Token exchange failed ({token_resp.status_code}): {token_resp.text[:200]}")

    tokens = token_resp.json()
    access_token = tokens.get("access_token")
    if not access_token:
        _fail(f"No access_token in response: {tokens}")

    _ok(f"Access token obtained: {access_token[:12]}...")

    # ------------------------------------------------------------------
    # Step 3: REST login → BhRestToken + rest_url
    # ------------------------------------------------------------------
    _step("Step 3: REST login")

    login_resp = client.get(
        BH_REST_LOGIN_URL,
        params={"version": "*", "access_token": access_token},
    )
    if login_resp.status_code != 200:
        _fail(f"REST login failed ({login_resp.status_code}): {login_resp.text[:200]}")

    login_data = login_resp.json()
    bh_rest_token = login_data.get("BhRestToken")
    rest_url = login_data.get("restUrl")

    if not bh_rest_token or not rest_url:
        _fail(f"Missing BhRestToken or restUrl: {login_data}")

    _ok(f"BhRestToken: {bh_rest_token[:12]}...")
    _ok(f"restUrl: {rest_url}")

    # ------------------------------------------------------------------
    # Step 4: Read canary placement
    # ------------------------------------------------------------------
    _step(f"Step 4: GET /entity/Placement/{CANARY_PLACEMENT_ID}")

    read_resp = client.get(
        f"{rest_url}entity/Placement/{CANARY_PLACEMENT_ID}",
        params={
            "BhRestToken": bh_rest_token,
            "fields": "id,status,customText1,dateLastModified",
        },
    )
    if read_resp.status_code != 200:
        _fail(f"Placement read failed ({read_resp.status_code}): {read_resp.text[:200]}")

    placement_data = read_resp.json().get("data", {})
    _ok(f"Placement read OK — status={placement_data.get('status')!r}")
    original_custom_text = placement_data.get("customText1") or ""

    # ------------------------------------------------------------------
    # Step 5: Write canary note to customText1
    # ------------------------------------------------------------------
    _step(f"Step 5: PUT /entity/Placement/{CANARY_PLACEMENT_ID}")

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    canary_note = f"[smoke-test {timestamp}]"
    new_custom_text = f"{original_custom_text} {canary_note}".strip()

    write_resp = client.post(
        f"{rest_url}entity/Placement/{CANARY_PLACEMENT_ID}",
        params={"BhRestToken": bh_rest_token},
        json={"customText1": new_custom_text},
    )
    if write_resp.status_code not in (200, 204):
        _fail(f"Placement write failed ({write_resp.status_code}): {write_resp.text[:200]}")

    _ok(f"Write OK — appended: {canary_note!r}")

    # ------------------------------------------------------------------
    # Step 6: Verify round-trip
    # ------------------------------------------------------------------
    _step("Step 6: Verify write round-trip")

    verify_resp = client.get(
        f"{rest_url}entity/Placement/{CANARY_PLACEMENT_ID}",
        params={"BhRestToken": bh_rest_token, "fields": "id,customText1"},
    )
    if verify_resp.status_code != 200:
        _fail(f"Verify read failed ({verify_resp.status_code}): {verify_resp.text[:200]}")

    verified_text = verify_resp.json().get("data", {}).get("customText1") or ""
    if canary_note not in verified_text:
        _fail(f"Canary note not found in customText1 after write. Got: {verified_text!r}")

    _ok("Round-trip verified — canary note present in customText1")

    print(f"\n{'='*60}")
    print("  ALL CHECKS PASSED")
    print(f"  Completed: {datetime.now(timezone.utc).isoformat()}")
    print("="*60)


if __name__ == "__main__":
    smoke_test()
