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
from datetime import date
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
    WriteResult,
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


# ---------------------------------------------------------------------------
# Write functions (Phase 4c)
# ---------------------------------------------------------------------------


async def update_placement_end_date(
    tenant_id: UUID,
    placement_id: int,
    end_date: date,
    db: AsyncSession,
    *,
    dry_run: bool = False,
) -> WriteResult:
    """Update the dateEnd field on a Placement.

    Args:
        tenant_id:    Tenant UUID — used to look up credentials.
        placement_id: Bullhorn Placement.id integer.
        end_date:     New end date to write.
        db:           Async DB session.
        dry_run:      When True, log the intended action but make no HTTP calls.

    Returns:
        WriteResult with entity_type="Placement", change_type="UPDATE".

    Raises:
        BullhornNotFound:    HTTP 404.
        BullhornAuthError:   HTTP 401.
        BullhornServerError: HTTP 5xx.
    """
    if dry_run:
        _log.info(
            "dry_run: would POST /entity/Placement/%d with %s",
            placement_id,
            {"dateEnd": end_date.isoformat()},
        )
        return WriteResult(
            entity_type="Placement",
            entity_id=placement_id,
            change_type="UPDATE",
            dry_run=True,
        )

    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/Placement/{placement_id}"

    _log.debug("POST %s dateEnd=%s (BhRestToken omitted)", url, end_date.isoformat())

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            url,
            params={"BhRestToken": session.bh_rest_token},
            json={"dateEnd": end_date.isoformat()},
        )

    _log.debug("POST %s → %s", url, response.status_code)
    _raise_for_status(response, f"Placement {placement_id}")

    body = response.json()
    return WriteResult(
        entity_type=body["changedEntityType"],
        entity_id=body["changedEntityId"],
        change_type=body["changeType"],
        dry_run=False,
    )


async def update_placement_status(
    tenant_id: UUID,
    placement_id: int,
    status: str,
    db: AsyncSession,
    *,
    dry_run: bool = False,
) -> WriteResult:
    """Update the status field on a Placement.

    Args:
        tenant_id:    Tenant UUID — used to look up credentials.
        placement_id: Bullhorn Placement.id integer.
        status:       New status string (e.g. "Completed", "Terminated", "Resigned").
                      Verify exact strings via GET /meta/Placement or
                      GET /options/PlacementStatusLookup — may be tenant-customized.
        db:           Async DB session.
        dry_run:      When True, log the intended action but make no HTTP calls.

    Returns:
        WriteResult with entity_type="Placement", change_type="UPDATE".

    Raises:
        BullhornNotFound:    HTTP 404.
        BullhornAuthError:   HTTP 401.
        BullhornServerError: HTTP 5xx.
    """
    if dry_run:
        _log.info(
            "dry_run: would POST /entity/Placement/%d with %s",
            placement_id,
            {"status": status},
        )
        return WriteResult(
            entity_type="Placement",
            entity_id=placement_id,
            change_type="UPDATE",
            dry_run=True,
        )

    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/Placement/{placement_id}"

    _log.debug("POST %s status=%s (BhRestToken omitted)", url, status)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            url,
            params={"BhRestToken": session.bh_rest_token},
            json={"status": status},
        )

    _log.debug("POST %s → %s", url, response.status_code)
    _raise_for_status(response, f"Placement {placement_id}")

    body = response.json()
    return WriteResult(
        entity_type=body["changedEntityType"],
        entity_id=body["changedEntityId"],
        change_type=body["changeType"],
        dry_run=False,
    )


async def add_placement_note(
    tenant_id: UUID,
    placement_id: int,
    body: str,
    db: AsyncSession,
    *,
    recruiter_user_id: int | None = None,
    dry_run: bool = False,
) -> WriteResult:
    """Create a Note linked to a Placement.

    The Note is created via a single PUT /entity/Note with the placement
    association embedded in the body as `placements: [{id: <placement_id>}]`.

    Args:
        tenant_id:          Tenant UUID — used to look up credentials.
        placement_id:       Bullhorn Placement.id to associate the note with.
        body:               Note text (maps to Bullhorn `comments` field).
        db:                 Async DB session.
        recruiter_user_id:  Optional Bullhorn CorporateUser.id — populates
                            `personReference` in the Note body. Omitted when None.
        dry_run:            When True, log the intended action but make no HTTP calls.

    Returns:
        WriteResult with entity_type="Note", change_type="INSERT".

    Raises:
        BullhornNotFound:    HTTP 404.
        BullhornAuthError:   HTTP 401.
        BullhornServerError: HTTP 5xx.
    """
    payload: dict[str, object] = {
        "comments": body,
        "action": "Note",
        "isDeleted": False,
        "placements": [{"id": placement_id}],
    }
    if recruiter_user_id is not None:
        payload["personReference"] = {"id": recruiter_user_id}

    if dry_run:
        _log.info(
            "dry_run: would PUT /entity/Note with %s",
            payload,
        )
        return WriteResult(
            entity_type="Note",
            entity_id=placement_id,
            change_type="INSERT",
            dry_run=True,
        )

    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/Note"

    _log.debug("PUT %s placement_id=%d (BhRestToken omitted)", url, placement_id)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.put(
            url,
            params={"BhRestToken": session.bh_rest_token},
            json=payload,
        )

    _log.debug("PUT %s → %s", url, response.status_code)
    _raise_for_status(response, f"Note for placement {placement_id}")

    resp_body = response.json()
    return WriteResult(
        entity_type=resp_body["changedEntityType"],
        entity_id=resp_body["changedEntityId"],
        change_type=resp_body["changeType"],
        dry_run=False,
    )


async def set_charge_hold(
    tenant_id: UUID,
    billable_charge_id: int,
    reason: str,
    db: AsyncSession,
    *,
    dry_run: bool = False,
) -> WriteResult:
    """Place a BillableCharge on hold.

    Sets `status="Hold"` and writes the reason string into `comments`.

    Note: BillableCharge is not in the public REST docs. Exact field names
    were confirmed via GET /meta/BillableCharge during Phase 4. If the sandbox
    returns different field names update both this function and
    docs/bullhorn-api/README.md.

    Args:
        tenant_id:           Tenant UUID — used to look up credentials.
        billable_charge_id:  Bullhorn BillableCharge.id integer.
        reason:              Human-readable reason text stored in `comments`.
        db:                  Async DB session.
        dry_run:             When True, log the intended action but make no HTTP calls.

    Returns:
        WriteResult with entity_type="BillableCharge", change_type="UPDATE".

    Raises:
        BullhornNotFound:    HTTP 404.
        BullhornAuthError:   HTTP 401.
        BullhornServerError: HTTP 5xx.
    """
    if dry_run:
        _log.info(
            "dry_run: would POST /entity/BillableCharge/%d with %s",
            billable_charge_id,
            {"status": "Hold", "comments": reason},
        )
        return WriteResult(
            entity_type="BillableCharge",
            entity_id=billable_charge_id,
            change_type="UPDATE",
            dry_run=True,
        )

    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/BillableCharge/{billable_charge_id}"

    _log.debug("POST %s status=Hold (BhRestToken omitted)", url)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            url,
            params={"BhRestToken": session.bh_rest_token},
            json={"status": "Hold", "comments": reason},
        )

    _log.debug("POST %s → %s", url, response.status_code)
    _raise_for_status(response, f"BillableCharge {billable_charge_id}")

    body = response.json()
    return WriteResult(
        entity_type=body["changedEntityType"],
        entity_id=body["changedEntityId"],
        change_type=body["changeType"],
        dry_run=False,
    )


async def release_charge_hold(
    tenant_id: UUID,
    billable_charge_id: int,
    db: AsyncSession,
    *,
    dry_run: bool = False,
) -> WriteResult:
    """Release a BillableCharge from hold by setting status back to Active.

    Args:
        tenant_id:           Tenant UUID — used to look up credentials.
        billable_charge_id:  Bullhorn BillableCharge.id integer.
        db:                  Async DB session.
        dry_run:             When True, log the intended action but make no HTTP calls.

    Returns:
        WriteResult with entity_type="BillableCharge", change_type="UPDATE".

    Raises:
        BullhornNotFound:    HTTP 404.
        BullhornAuthError:   HTTP 401.
        BullhornServerError: HTTP 5xx.
    """
    if dry_run:
        _log.info(
            "dry_run: would POST /entity/BillableCharge/%d with %s",
            billable_charge_id,
            {"status": "Active"},
        )
        return WriteResult(
            entity_type="BillableCharge",
            entity_id=billable_charge_id,
            change_type="UPDATE",
            dry_run=True,
        )

    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/BillableCharge/{billable_charge_id}"

    _log.debug("POST %s status=Active (BhRestToken omitted)", url)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            url,
            params={"BhRestToken": session.bh_rest_token},
            json={"status": "Active"},
        )

    _log.debug("POST %s → %s", url, response.status_code)
    _raise_for_status(response, f"BillableCharge {billable_charge_id}")

    body = response.json()
    return WriteResult(
        entity_type=body["changedEntityType"],
        entity_id=body["changedEntityId"],
        change_type=body["changeType"],
        dry_run=False,
    )


# ---------------------------------------------------------------------------
# Verify (read-back) functions (Phase 4c)
# ---------------------------------------------------------------------------


async def verify_placement_end_date(
    tenant_id: UUID,
    placement_id: int,
    expected_date: date,
    db: AsyncSession,
) -> bool:
    """Confirm the Placement's dateEnd matches expected_date.

    Calls get_placement internally — does not perform any write.

    Args:
        tenant_id:     Tenant UUID.
        placement_id:  Bullhorn Placement.id integer.
        expected_date: The date that must appear on the Placement row.
        db:            Async DB session.

    Returns:
        True if Placement.date_end == expected_date, False otherwise.
    """
    placement = await get_placement(tenant_id, placement_id, db)
    return placement.date_end == expected_date


async def verify_placement_status(
    tenant_id: UUID,
    placement_id: int,
    expected_status: str,
    db: AsyncSession,
) -> bool:
    """Confirm the Placement's status matches expected_status.

    Calls get_placement internally — does not perform any write.

    Args:
        tenant_id:       Tenant UUID.
        placement_id:    Bullhorn Placement.id integer.
        expected_status: The status string that must appear on the Placement row.
        db:              Async DB session.

    Returns:
        True if Placement.status == expected_status, False otherwise.
    """
    placement = await get_placement(tenant_id, placement_id, db)
    return placement.status == expected_status


async def verify_placement_note_exists(
    tenant_id: UUID,
    placement_id: int,
    note_id: int,
    db: AsyncSession,
) -> bool:
    """Confirm a Note exists and is linked to the given Placement.

    Fetches GET /entity/Note/<note_id>?fields=id,placements(id) and checks
    that placement_id appears in the returned placements collection.

    Args:
        tenant_id:    Tenant UUID.
        placement_id: Bullhorn Placement.id that must be in the note's placements.
        note_id:      Bullhorn Note.id to verify.
        db:           Async DB session.

    Returns:
        True if the Note lists placement_id in its placements, False otherwise.

    Raises:
        BullhornNotFound:  HTTP 404 — note does not exist.
        BullhornAuthError: HTTP 401.
    """
    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/Note/{note_id}"

    _log.debug("GET %s fields=id,placements(id) (BhRestToken omitted)", url)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            url,
            params={
                "fields": "id,placements(id)",
                "BhRestToken": session.bh_rest_token,
            },
        )

    _log.debug("GET %s → %s", url, response.status_code)
    _raise_for_status(response, f"Note {note_id}")

    data = response.json()["data"]
    linked_ids = {row["id"] for row in data.get("placements", {}).get("data", [])}
    return placement_id in linked_ids


async def verify_charge_hold(
    tenant_id: UUID,
    billable_charge_id: int,
    db: AsyncSession,
) -> bool:
    """Confirm a BillableCharge is on hold (status == "Hold").

    Args:
        tenant_id:           Tenant UUID.
        billable_charge_id:  Bullhorn BillableCharge.id integer.
        db:                  Async DB session.

    Returns:
        True if status == "Hold", False otherwise.

    Raises:
        BullhornNotFound:  HTTP 404.
        BullhornAuthError: HTTP 401.
    """
    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/BillableCharge/{billable_charge_id}"

    _log.debug("GET %s fields=id,status,comments (BhRestToken omitted)", url)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            url,
            params={
                "fields": "id,status,comments",
                "BhRestToken": session.bh_rest_token,
            },
        )

    _log.debug("GET %s → %s", url, response.status_code)
    _raise_for_status(response, f"BillableCharge {billable_charge_id}")

    data = response.json()["data"]
    return data.get("status") == "Hold"


async def verify_charge_released(
    tenant_id: UUID,
    billable_charge_id: int,
    db: AsyncSession,
) -> bool:
    """Confirm a BillableCharge hold has been released (status != "Hold").

    Args:
        tenant_id:           Tenant UUID.
        billable_charge_id:  Bullhorn BillableCharge.id integer.
        db:                  Async DB session.

    Returns:
        True if status != "Hold", False if status is still "Hold".

    Raises:
        BullhornNotFound:  HTTP 404.
        BullhornAuthError: HTTP 401.
    """
    session = await get_bh_session(tenant_id, db)
    url = f"{session.rest_url}/entity/BillableCharge/{billable_charge_id}"

    _log.debug("GET %s fields=id,status,comments (BhRestToken omitted)", url)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            url,
            params={
                "fields": "id,status,comments",
                "BhRestToken": session.bh_rest_token,
            },
        )

    _log.debug("GET %s → %s", url, response.status_code)
    _raise_for_status(response, f"BillableCharge {billable_charge_id}")

    data = response.json()["data"]
    return data.get("status") != "Hold"
