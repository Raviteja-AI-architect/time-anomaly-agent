#!/usr/bin/env python3
"""Phase 4d — discover Bullhorn entity field shapes against the live sandbox.

Writes JSON snapshots to docs/bullhorn-api/metadata-snapshots/ (gitignored).
Run once per environment; read the snapshots to update README + dataclasses.

Requires in .env:
    BULLHORN_CLIENT_ID, BULLHORN_CLIENT_SECRET,
    BULLHORN_API_USER, BULLHORN_API_PASSWORD,
    BULLHORN_AUTH_URL, BULLHORN_TOKEN_URL, BULLHORN_REST_LOGIN_URL

Usage:
    cd <project-root>
    python scripts/explore_bullhorn_metadata.py
    # or with a specific placement to canary-read:
    python scripts/explore_bullhorn_metadata.py --placement-id 12345
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.config.settings import settings  # noqa: E402

OUT_DIR = ROOT / "docs" / "bullhorn-api" / "metadata-snapshots"

ENTITIES = [
    "TimesheetVersion",
    "TimesheetEntry",
    "Placement",
    "BillableCharge",
    "Note",
    "Timesheet",
]


async def _oauth_login(client: httpx.AsyncClient) -> tuple[str, str]:
    """Run the 3-step Bullhorn OAuth flow. Returns (bh_rest_token, rest_url).

    Bullhorn's authorize endpoint load-balances to a regional cluster
    (e.g. auth-west9) before issuing the code redirect.  We must follow
    all intermediate redirects and extract the code from the *final* URL.
    """
    # Step 1: authorize → follow all redirects → grab code from final URL.
    # Use a dedicated client that follows redirects so the regional hop is
    # transparent; the final redirect contains ?code=<value>.
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as auth_client:
        r1 = await auth_client.get(
            settings.BULLHORN_AUTH_URL,
            params={
                "client_id": settings.BULLHORN_CLIENT_ID,
                "response_type": "code",
                "username": settings.BULLHORN_API_USER,
                "password": settings.BULLHORN_API_PASSWORD,
                "action": "Login",
            },
        )
    # After following all redirects the final URL carries the code.
    final_url = str(r1.url)
    code = parse_qs(urlparse(final_url).query).get("code", [None])[0]
    if not code:
        # Fallback: check Location header on the last response.
        location = r1.headers.get("Location", "")
        code = parse_qs(urlparse(location).query).get("code", [None])[0]
    if not code:
        print(f"[ERROR] No 'code' found after authorize redirect chain.")
        print(f"  Final URL : {final_url}")
        print(f"  Status    : {r1.status_code}")
        print(f"  Headers   : {dict(r1.headers)}")
        sys.exit(1)
    print(f"[auth] Step 1 OK — got auth code")

    # Step 2: exchange code for access token (also may redirect regionally).
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as tok_client:
        r2 = await tok_client.post(
            settings.BULLHORN_TOKEN_URL,
            params={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": settings.BULLHORN_CLIENT_ID,
                "client_secret": settings.BULLHORN_CLIENT_SECRET,
            },
        )
    if r2.status_code != 200:
        print(f"[ERROR] Step 2 token exchange failed — {r2.status_code}: {r2.text[:400]}")
        sys.exit(1)
    token_data = r2.json()
    access_token = token_data["access_token"]
    print(f"[auth] Step 2 OK — access_token obtained (expires_in={token_data.get('expires_in')}s)")

    # Step 3: REST login → BhRestToken + restUrl (also may redirect regionally).
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as rest_client:
        r3 = await rest_client.get(
            settings.BULLHORN_REST_LOGIN_URL,
            params={"version": "*", "access_token": access_token},
        )
    if r3.status_code != 200:
        print(f"[ERROR] Step 3 REST login failed — {r3.status_code}: {r3.text[:400]}")
        sys.exit(1)
    login_data = r3.json()
    bh_rest_token = login_data["BhRestToken"]
    rest_url = login_data["restUrl"].rstrip("/")
    print(f"[auth] Step 3 OK — BhRestToken obtained, restUrl={rest_url}")
    return bh_rest_token, rest_url


async def _fetch_meta(
    client: httpx.AsyncClient,
    rest_url: str,
    token: str,
    entity: str,
) -> dict:
    url = f"{rest_url}/meta/{entity}"
    r = await client.get(url, params={"BhRestToken": token, "fields": "*"})
    if r.status_code != 200:
        print(f"[WARN] GET /meta/{entity} → {r.status_code}: {r.text[:200]}")
        return {"_error": r.status_code, "_body": r.text[:200]}
    return r.json()


async def _fetch_options(
    client: httpx.AsyncClient,
    rest_url: str,
    token: str,
    entity: str,
) -> dict:
    url = f"{rest_url}/options/{entity}"
    r = await client.get(url, params={"BhRestToken": token, "count": "200"})
    if r.status_code != 200:
        print(f"[WARN] GET /options/{entity} → {r.status_code}: {r.text[:200]}")
        return {"_error": r.status_code, "_body": r.text[:200]}
    return r.json()


async def _fetch_placement(
    client: httpx.AsyncClient,
    rest_url: str,
    token: str,
    placement_id: int,
) -> dict:
    fields = (
        "id,status,dateBegin,dateEnd,employmentType,payRate,billRate,"
        "candidate(id,firstName,lastName,phone,email,mobile),"
        "owner(id,firstName,lastName,email),"
        "clientCorporation(id,name)"
    )
    url = f"{rest_url}/entity/Placement/{placement_id}"
    r = await client.get(url, params={"BhRestToken": token, "fields": fields})
    if r.status_code != 200:
        print(f"[WARN] GET /entity/Placement/{placement_id} → {r.status_code}")
        return {"_error": r.status_code}
    return r.json()


async def main(placement_id: int | None) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
        bh_rest_token, rest_url = await _oauth_login(client)

        for entity in ENTITIES:
            print(f"[meta] Fetching /meta/{entity} …", end=" ", flush=True)
            data = await _fetch_meta(client, rest_url, bh_rest_token, entity)
            out_path = OUT_DIR / f"meta_{entity}.json"
            out_path.write_text(json.dumps(data, indent=2))
            field_count = len(data.get("fields", []))
            print(f"{field_count} fields → {out_path.name}")

        print("[meta] Fetching /options/PlacementStatusLookup …", end=" ", flush=True)
        opts = await _fetch_options(client, rest_url, bh_rest_token, "PlacementStatusLookup")
        out_path = OUT_DIR / "options_PlacementStatusLookup.json"
        out_path.write_text(json.dumps(opts, indent=2))
        option_count = len(opts.get("data", []))
        print(f"{option_count} options → {out_path.name}")

        if placement_id:
            print(f"[canary] Reading placement {placement_id} …", end=" ", flush=True)
            p_data = await _fetch_placement(client, rest_url, bh_rest_token, placement_id)
            out_path = OUT_DIR / f"canary_placement_{placement_id}.json"
            out_path.write_text(json.dumps(p_data, indent=2))
            print(f"OK → {out_path.name}")

    print(f"\n[done] Snapshots written to {OUT_DIR}")
    print("Next: read the snapshots and update docs/bullhorn-api/README.md + src/bullhorn/models.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch Bullhorn metadata snapshots for Phase 4d")
    parser.add_argument("--placement-id", type=int, default=None, help="Optional: canary-read a specific placement")
    args = parser.parse_args()
    asyncio.run(main(args.placement_id))
