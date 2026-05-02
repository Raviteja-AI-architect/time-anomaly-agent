"""Unit tests for src/bullhorn/ats.py

Spec: Phase 4b — async gateway functions for Bullhorn BH1 ATS REST API.

Functions under test:
  - get_placement(tenant_id, placement_id, db) -> Placement
  - get_placement_timesheets(tenant_id, placement_id, db) -> list[Timesheet]

Behavior under test:
  - get_bh_session is called to acquire BhSession(bh_rest_token, rest_url)
  - BhRestToken is passed as a query parameter on every HTTP request
  - Responses are parsed into typed dataclasses (no raw dicts returned)
  - 404 → BullhornNotFound
  - 401 → BullhornAuthError (ats.py does NOT retry on 401; caller must call refresh_token)
  - 429 → BullhornRateLimited
  - 5xx → BullhornServerError
  - 400 → BullhornValidationError

All HTTP is mocked with respx. DB session and get_bh_session are mocked with
unittest.mock.AsyncMock — same pattern as test_bullhorn_auth.py. No real HTTP.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
import respx
import httpx


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TENANT_ID = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
PLACEMENT_ID = 123
REST_URL = "https://rest91.bullhornstaffing.com/rest-services/1234ABC"
BH_TOKEN = "test-bh-rest-token-xyz"

_GET_BH_SESSION_PATH = "src.bullhorn.ats.get_bh_session"


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


def _make_fake_bh_session():
    """Return a fake BhSession-like object (duck typed — same shape as the real one)."""
    from src.bullhorn.auth import BhSession

    return BhSession(bh_rest_token=BH_TOKEN, rest_url=REST_URL)


def _make_db_session():
    """Return a minimal mock AsyncSession — ats.py only passes it to get_bh_session."""
    from unittest.mock import MagicMock

    db = MagicMock()
    db.execute = AsyncMock()
    return db


def _patch_get_bh_session(session=None):
    """Return a context manager that patches get_bh_session to return a fake BhSession."""
    fake_session = session or _make_fake_bh_session()
    return patch(_GET_BH_SESSION_PATH, new=AsyncMock(return_value=fake_session))


def _placement_json() -> dict:
    """Realistic Bullhorn GET /entity/Placement response body."""
    return {
        "data": {
            "id": PLACEMENT_ID,
            "status": "Active",
            "dateBegin": "2025-01-06",
            "dateEnd": "2025-12-31",
            "employmentType": "Contract",
            "payRate": "35.00",
            "billRate": "55.00",
            "candidate": {
                "id": 1001,
                "firstName": "Jane",
                "lastName": "Doe",
                "phone": "555-111-2222",
                "email": "jane.doe@example.com",
                "mobile": "555-333-4444",
            },
            "owner": {
                "id": 42,
                "firstName": "Recruiter",
                "lastName": "Smith",
                "email": "recruiter.smith@agency.com",
            },
            "clientCorporation": {
                "id": 7,
                "name": "Acme Corp",
            },
        }
    }


def _timesheet_row(*, ts_id: int = 456, hours: str = "40.00") -> dict:
    """One Bullhorn Timesheet row as returned by the query endpoint."""
    return {
        "id": ts_id,
        "endDate": "2025-01-10",
        "hoursWorked": hours,
        "timesheetEntryApprovalStatusLookup": "Approved",
        "processingStatus": "Completed",
        "dateLastModified": "2025-01-11T09:00:00Z",
        "lastTimeSheetVersion": {"id": 789},
        "externalID": "EXT-001",
        "placement": {"id": PLACEMENT_ID},
        "candidate": {"id": 1001},
    }


def _timesheets_json(rows: list[dict] | None = None) -> dict:
    """Realistic Bullhorn GET /query/Timesheet response body."""
    if rows is None:
        rows = [_timesheet_row(ts_id=456), _timesheet_row(ts_id=457, hours="32.00")]
    return {"data": rows}


# ---------------------------------------------------------------------------
# get_placement — success
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_success() -> None:
    """get_placement must return a Placement dataclass with correct field values
    when Bullhorn returns a 200 response."""
    from src.bullhorn.ats import get_placement
    from src.bullhorn.models import Placement, Candidate, BullhornUser, ClientCorporation

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=_placement_json())
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement(TENANT_ID, PLACEMENT_ID, db)

    assert isinstance(result, Placement), (
        f"get_placement must return a Placement dataclass, got {type(result)}"
    )
    assert result.id == PLACEMENT_ID
    assert result.status == "Active"
    assert result.date_begin == date(2025, 1, 6)
    assert result.date_end == date(2025, 12, 31)
    assert result.employment_type == "Contract"
    assert result.pay_rate == Decimal("35.00")
    assert result.bill_rate == Decimal("55.00")

    # Nested dataclasses
    assert isinstance(result.candidate, Candidate)
    assert result.candidate.id == 1001
    assert result.candidate.first_name == "Jane"
    assert result.candidate.email == "jane.doe@example.com"

    assert isinstance(result.owner, BullhornUser)
    assert result.owner.id == 42
    assert result.owner.first_name == "Recruiter"

    assert isinstance(result.client_corporation, ClientCorporation)
    assert result.client_corporation.id == 7
    assert result.client_corporation.name == "Acme Corp"


@respx.mock
async def test_get_placement_sends_bh_rest_token_as_query_param() -> None:
    """BhRestToken must be present as a query param in the request to Bullhorn."""
    from src.bullhorn.ats import get_placement

    route = respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=_placement_json())
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        await get_placement(TENANT_ID, PLACEMENT_ID, db)

    assert route.called, "No request was made to the Placement endpoint"
    request = route.calls.last.request
    assert "BhRestToken" in str(request.url), (
        f"BhRestToken must be in the query string. Got URL: {request.url}"
    )
    assert BH_TOKEN in str(request.url), (
        f"The actual token value must appear in the URL query string. Got: {request.url}"
    )


# ---------------------------------------------------------------------------
# get_placement — error codes
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_404_raises_bullhorn_not_found() -> None:
    """404 from Bullhorn must raise BullhornNotFound."""
    from src.bullhorn.ats import get_placement
    from src.bullhorn.exceptions import BullhornNotFound

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(404, json={"errorMessage": "Placement not found"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornNotFound):
            await get_placement(TENANT_ID, PLACEMENT_ID, db)


@respx.mock
async def test_get_placement_401_raises_bullhorn_auth_error() -> None:
    """401 from Bullhorn must raise BullhornAuthError.
    ats.py must NOT retry on 401 — the caller is responsible for calling refresh_token."""
    from src.bullhorn.ats import get_placement
    from src.bullhorn.exceptions import BullhornAuthError

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(401, json={"errorMessage": "Unauthorized"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornAuthError):
            await get_placement(TENANT_ID, PLACEMENT_ID, db)


@respx.mock
async def test_get_placement_429_raises_bullhorn_rate_limited() -> None:
    """429 from Bullhorn must raise BullhornRateLimited."""
    from src.bullhorn.ats import get_placement
    from src.bullhorn.exceptions import BullhornRateLimited

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(429, json={"errorMessage": "Too many requests"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornRateLimited):
            await get_placement(TENANT_ID, PLACEMENT_ID, db)


@respx.mock
async def test_get_placement_500_raises_bullhorn_server_error() -> None:
    """5xx from Bullhorn must raise BullhornServerError."""
    from src.bullhorn.ats import get_placement
    from src.bullhorn.exceptions import BullhornServerError

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(500, json={"errorMessage": "Internal Server Error"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornServerError):
            await get_placement(TENANT_ID, PLACEMENT_ID, db)


@respx.mock
async def test_get_placement_400_raises_bullhorn_validation_error() -> None:
    """400 from Bullhorn must raise BullhornValidationError."""
    from src.bullhorn.ats import get_placement
    from src.bullhorn.exceptions import BullhornValidationError

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(400, json={"errorMessage": "bad field"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornValidationError):
            await get_placement(TENANT_ID, PLACEMENT_ID, db)


# ---------------------------------------------------------------------------
# get_placement — Bullhorn sends numbers as strings in some contexts
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_handles_numeric_rates_as_strings() -> None:
    """Bullhorn returns Decimal fields as strings in some contexts.
    pay_rate and bill_rate must be parsed correctly whether they are strings or numbers."""
    from src.bullhorn.ats import get_placement

    body = _placement_json()
    # Override with string representations (common Bullhorn quirk)
    body["data"]["payRate"] = "42.50"
    body["data"]["billRate"] = "68.00"

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=body)
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement(TENANT_ID, PLACEMENT_ID, db)

    assert result.pay_rate == Decimal("42.50"), (
        f"pay_rate from string '42.50' must parse to Decimal('42.50'), got {result.pay_rate!r}"
    )
    assert result.bill_rate == Decimal("68.00")


@respx.mock
async def test_get_placement_handles_numeric_rates_as_numbers() -> None:
    """pay_rate and bill_rate must also be accepted when returned as JSON numbers."""
    from src.bullhorn.ats import get_placement

    body = _placement_json()
    body["data"]["payRate"] = 42.5
    body["data"]["billRate"] = 68.0

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=body)
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement(TENANT_ID, PLACEMENT_ID, db)

    assert result.pay_rate == Decimal("42.5")
    assert result.bill_rate == Decimal("68.0")


# ---------------------------------------------------------------------------
# get_placement — owner is None (no recruiter assigned)
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_owner_none_when_absent() -> None:
    """When Bullhorn omits the owner field (or sends null), Placement.owner must be None."""
    from src.bullhorn.ats import get_placement

    body = _placement_json()
    body["data"]["owner"] = None

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=body)
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement(TENANT_ID, PLACEMENT_ID, db)

    assert result.owner is None, (
        f"Placement.owner must be None when the API sends null. Got: {result.owner!r}"
    )


# ---------------------------------------------------------------------------
# get_placement_timesheets — success
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_timesheets_success() -> None:
    """get_placement_timesheets must return a list[Timesheet] with correct field values
    when Bullhorn returns a 200 response with two rows."""
    from src.bullhorn.ats import get_placement_timesheets
    from src.bullhorn.models import Timesheet

    respx.get(f"{REST_URL}/query/Timesheet").mock(
        return_value=httpx.Response(200, json=_timesheets_json())
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement_timesheets(TENANT_ID, PLACEMENT_ID, db)

    assert isinstance(result, list), (
        f"get_placement_timesheets must return a list, got {type(result)}"
    )
    assert len(result) == 2, f"Expected 2 timesheets, got {len(result)}"

    first = result[0]
    assert isinstance(first, Timesheet), (
        f"Each item must be a Timesheet dataclass, got {type(first)}"
    )
    assert first.id == 456
    assert first.placement_id == PLACEMENT_ID
    assert first.candidate_id == 1001
    assert first.end_date == date(2025, 1, 10)
    assert first.hours_worked == Decimal("40.00")
    assert first.approval_status == "Approved"
    assert first.processing_status == "Completed"
    assert first.last_timesheet_version_id == 789
    assert first.external_id == "EXT-001"

    second = result[1]
    assert second.id == 457
    assert second.hours_worked == Decimal("32.00")


@respx.mock
async def test_get_placement_timesheets_placement_id_in_query_string() -> None:
    """The placement_id filter must appear in the request query string sent to Bullhorn."""
    from src.bullhorn.ats import get_placement_timesheets

    route = respx.get(f"{REST_URL}/query/Timesheet").mock(
        return_value=httpx.Response(200, json=_timesheets_json())
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        await get_placement_timesheets(TENANT_ID, PLACEMENT_ID, db)

    assert route.called, "No request was made to the Timesheet query endpoint"
    request = route.calls.last.request
    url_str = str(request.url)

    assert str(PLACEMENT_ID) in url_str, (
        f"placement_id={PLACEMENT_ID} must appear in the query string. Got: {url_str}"
    )
    assert "BhRestToken" in url_str, (
        f"BhRestToken must be in the query string. Got: {url_str}"
    )
    assert BH_TOKEN in url_str, (
        f"The actual token value must appear in the query string. Got: {url_str}"
    )


# ---------------------------------------------------------------------------
# get_placement_timesheets — empty result
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_timesheets_empty_returns_empty_list() -> None:
    """When Bullhorn returns { 'data': [] }, get_placement_timesheets must return []."""
    from src.bullhorn.ats import get_placement_timesheets

    respx.get(f"{REST_URL}/query/Timesheet").mock(
        return_value=httpx.Response(200, json={"data": []})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement_timesheets(TENANT_ID, PLACEMENT_ID, db)

    assert result == [], (
        f"Empty data array must produce an empty list, got {result!r}"
    )


# ---------------------------------------------------------------------------
# get_placement_timesheets — error codes
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_timesheets_404_raises_bullhorn_not_found() -> None:
    """404 from the timesheets query must raise BullhornNotFound."""
    from src.bullhorn.ats import get_placement_timesheets
    from src.bullhorn.exceptions import BullhornNotFound

    respx.get(f"{REST_URL}/query/Timesheet").mock(
        return_value=httpx.Response(404, json={"errorMessage": "Entity not found"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornNotFound):
            await get_placement_timesheets(TENANT_ID, PLACEMENT_ID, db)


@respx.mock
async def test_get_placement_timesheets_401_raises_bullhorn_auth_error() -> None:
    """401 from the timesheets query must raise BullhornAuthError.
    The function must NOT retry — the caller is responsible for invoking refresh_token."""
    from src.bullhorn.ats import get_placement_timesheets
    from src.bullhorn.exceptions import BullhornAuthError

    respx.get(f"{REST_URL}/query/Timesheet").mock(
        return_value=httpx.Response(401, json={"errorMessage": "Unauthorized"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornAuthError):
            await get_placement_timesheets(TENANT_ID, PLACEMENT_ID, db)


# ---------------------------------------------------------------------------
# get_placement_timesheets — hoursWorked as string vs number
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_timesheets_hours_worked_as_string() -> None:
    """Bullhorn returns hoursWorked as a string in some contexts.
    Timesheet.hours_worked must be a Decimal regardless."""
    from src.bullhorn.ats import get_placement_timesheets

    rows = [_timesheet_row(ts_id=500, hours="37.50")]
    respx.get(f"{REST_URL}/query/Timesheet").mock(
        return_value=httpx.Response(200, json={"data": rows})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement_timesheets(TENANT_ID, PLACEMENT_ID, db)

    assert result[0].hours_worked == Decimal("37.50"), (
        f"hoursWorked='37.50' must parse to Decimal('37.50'), got {result[0].hours_worked!r}"
    )
    assert isinstance(result[0].hours_worked, Decimal)


@respx.mock
async def test_get_placement_timesheets_hours_worked_as_number() -> None:
    """hoursWorked as a JSON number must also be accepted and stored as Decimal."""
    from src.bullhorn.ats import get_placement_timesheets

    row = _timesheet_row(ts_id=501)
    row["hoursWorked"] = 40  # integer in JSON, not a string
    respx.get(f"{REST_URL}/query/Timesheet").mock(
        return_value=httpx.Response(200, json={"data": [row]})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement_timesheets(TENANT_ID, PLACEMENT_ID, db)

    assert isinstance(result[0].hours_worked, Decimal)
    assert result[0].hours_worked == Decimal("40")


# ---------------------------------------------------------------------------
# get_placement_timesheets — lastTimeSheetVersion absent
# ---------------------------------------------------------------------------


@respx.mock
async def test_get_placement_timesheets_version_id_none_when_absent() -> None:
    """When lastTimeSheetVersion is null or absent, last_timesheet_version_id must be None."""
    from src.bullhorn.ats import get_placement_timesheets

    row = _timesheet_row(ts_id=600)
    row["lastTimeSheetVersion"] = None

    respx.get(f"{REST_URL}/query/Timesheet").mock(
        return_value=httpx.Response(200, json={"data": [row]})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await get_placement_timesheets(TENANT_ID, PLACEMENT_ID, db)

    assert result[0].last_timesheet_version_id is None, (
        f"last_timesheet_version_id must be None when the API sends null. "
        f"Got: {result[0].last_timesheet_version_id!r}"
    )
