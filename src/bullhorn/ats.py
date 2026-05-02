"""Bullhorn BH1 ATS REST API gateway functions.

This module is the ONLY place that constructs HTTP requests to the Bullhorn
ATS REST API.  All other modules must import from src.bullhorn — never
instantiate httpx directly elsewhere.

Auth contract:
  - get_bh_session() returns a BhSession(bh_rest_token, rest_url) for the
    tenant.  The BhRestToken is passed as a query parameter on every request.
  - On 401 the caller is responsible for calling refresh_token() and retrying.
    ats.py does NOT retry on 401 itself; retrying here would mask stale-token
    bugs and make callers non-deterministic.

Logging:
  - Every outbound request is logged at DEBUG with method + URL.
  - The BhRestToken value is NEVER included in log output.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.bullhorn.auth import get_bh_session
from src.bullhorn.exceptions import (
    BullhornAuthError,
    BullhornNotFound,
    BullhornRateLimited,
    BullhornServerError,
    BullhornValidationError,
)
from src.bullhorn.models import (
    BullhornUser,
    Candidate,
    ClientCorporation,
    Placement,
    Timesheet,
    _parse_date,
    _parse_datetime,
    _parse_decimal,
)

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Field lists (single source of truth for the fields we request)
# ---------------------------------------------------------------------------

PLACEMENT_FIELDS = (
    "id,status,dateBegin,dateEnd,employmentType,payRate,billRate,"
    "candidate(id,firstName,lastName,phone,email,mobile),"
    "owner(id,firstName,lastName,email),"
    "clientCorporation(id,name)"
)

TIMESHEET_FIELDS = (
    "id,endDate,hoursWorked,timesheetEntryApprovalStatusLookup,"
    "processingStatus,dateLastModified,lastTimeSheetVersion(id),"
    "externalID,placement(id),candidate(id)"
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _raise_for_status(response: httpx.Response, context: str) -> None:
    """Map Bullhorn HTTP error codes to typed gateway exceptions.

    Args:
        response: The httpx Response to inspect.
        context:  A short label for log messages, e.g. "Placement 123".
    """
    status = response.status_code
    if status == 200:
        return

    # Try to extract Bullhorn's error message from the body.
    try:
        error_message = response.json().get("errorMessage", "")
    except Exception:
        error_message = response.text

    if status == 400:
        raise BullhornValidationError(error_message)
    if status == 401:
        raise BullhornAuthError("Unauthorized — call refresh_token and retry")
    if status == 404:
        raise BullhornNotFound(f"{context} not found")
    if status == 429:
        raise BullhornRateLimited("Rate limited")
    if status >= 500:
        raise BullhornServerError(f"Server error {status}")

    # Unexpected non-200 — surface it as a server error so callers don't
    # silently swallow it.
    raise BullhornServerError(f"Unexpected status {status} for {context}")


# ---------------------------------------------------------------------------
# Public gateway functions
# ---------------------------------------------------------------------------


async def get_placement(
    tenant_id: UUID,
    placement_id: int,
    db: AsyncSession,
) -> Placement:
    """Fetch a single Placement by ID from Bullhorn ATS.

    Args:
        tenant_id:    Tenant UUID — used to look up credentials.
        placement_id: Bullhorn Placement.id integer.
        db:           Async DB session (passed through to get_bh_session).

    Returns:
        A frozen Placement dataclass with nested Candidate, BullhornUser, and
        ClientCorporation sub-objects.

    Raises:
        BullhornNotFound:        HTTP 404 — placement does not exist.
        BullhornAuthError:       HTTP 401 — token expired; caller must refresh.
        BullhornRateLimited:     HTTP 429 — caller should back off and retry.
        BullhornServerError:     HTTP 5xx — Bullhorn-side failure.
        BullhornValidationError: HTTP 400 — bad request parameters.
    """
    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/Placement/{placement_id}"

    _log.debug("GET %s (BhRestToken omitted)", url)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            url,
            params={
                "fields": PLACEMENT_FIELDS,
                "BhRestToken": session.bh_rest_token,
            },
        )

    _log.debug("GET %s → %s", url, response.status_code)

    _raise_for_status(response, f"Placement {placement_id}")

    data = response.json()["data"]

    candidate_raw = data.get("candidate", {})
    owner_raw = data.get("owner")
    corp_raw = data.get("clientCorporation", {})

    candidate = Candidate(
        id=candidate_raw["id"],
        first_name=candidate_raw.get("firstName", ""),
        last_name=candidate_raw.get("lastName", ""),
        phone=candidate_raw.get("phone"),
        email=candidate_raw.get("email"),
        mobile=candidate_raw.get("mobile"),
    )

    owner = (
        BullhornUser(
            id=owner_raw["id"],
            first_name=owner_raw.get("firstName", ""),
            last_name=owner_raw.get("lastName", ""),
            email=owner_raw.get("email"),
        )
        if owner_raw
        else None
    )

    corp = ClientCorporation(
        id=corp_raw["id"],
        name=corp_raw.get("name", ""),
    )

    return Placement(
        id=data["id"],
        status=data.get("status", ""),
        date_begin=_parse_date(data.get("dateBegin")),
        date_end=_parse_date(data.get("dateEnd")),
        employment_type=data.get("employmentType"),
        pay_rate=_parse_decimal(data.get("payRate")),
        bill_rate=_parse_decimal(data.get("billRate")),
        candidate=candidate,
        owner=owner,
        client_corporation=corp,
    )


async def get_placement_timesheets(
    tenant_id: UUID,
    placement_id: int,
    db: AsyncSession,
) -> list[Timesheet]:
    """Fetch all Timesheets for a Placement from Bullhorn ATS.

    Uses the JPQL query endpoint:
      GET /query/Timesheet?where=placement.id=<id>&fields=...&orderBy=-endDate

    Args:
        tenant_id:    Tenant UUID — used to look up credentials.
        placement_id: Bullhorn Placement.id integer.
        db:           Async DB session (passed through to get_bh_session).

    Returns:
        A list of frozen Timesheet dataclasses ordered by endDate descending
        (most recent first), empty list if no timesheets exist.

    Raises:
        BullhornNotFound:        HTTP 404.
        BullhornAuthError:       HTTP 401 — caller must refresh and retry.
        BullhornRateLimited:     HTTP 429.
        BullhornServerError:     HTTP 5xx.
        BullhornValidationError: HTTP 400.
    """
    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/query/Timesheet"

    _log.debug("GET %s where=placement.id=%s (BhRestToken omitted)", url, placement_id)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            url,
            params={
                "where": f"placement.id={placement_id}",
                "fields": TIMESHEET_FIELDS,
                "orderBy": "-endDate",
                "count": "20",
                "BhRestToken": session.bh_rest_token,
            },
        )

    _log.debug("GET %s → %s", url, response.status_code)

    _raise_for_status(response, f"Timesheets for placement {placement_id}")

    rows = response.json().get("data", [])

    return [
        Timesheet(
            id=row["id"],
            placement_id=row.get("placement", {}).get("id", placement_id),
            candidate_id=row.get("candidate", {}).get("id", 0),
            end_date=_parse_date(row.get("endDate")),
            hours_worked=_parse_decimal(row.get("hoursWorked")) or Decimal("0"),
            approval_status=row.get("timesheetEntryApprovalStatusLookup", ""),
            processing_status=row.get("processingStatus", ""),
            date_last_modified=_parse_datetime(row.get("dateLastModified")),
            last_timesheet_version_id=(
                row["lastTimeSheetVersion"]["id"]
                if row.get("lastTimeSheetVersion")
                else None
            ),
            external_id=row.get("externalID"),
        )
        for row in rows
    ]
