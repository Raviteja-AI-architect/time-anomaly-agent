"""Unit tests for Phase 4c write + verify functions in src/bullhorn/ats.py.

Spec: Phase 4c — Bullhorn ATS gateway write operations.

Functions under test (none of these exist yet — all tests must be RED):
  Write functions:
    - update_placement_end_date(tenant_id, placement_id, end_date, db, *, dry_run=False)
    - update_placement_status(tenant_id, placement_id, status, db, *, dry_run=False)
    - add_placement_note(tenant_id, placement_id, body, db, *, recruiter_user_id=None, dry_run=False)
    - set_charge_hold(tenant_id, billable_charge_id, reason, db, *, dry_run=False)
    - release_charge_hold(tenant_id, billable_charge_id, db, *, dry_run=False)

  Verify (read-back) functions:
    - verify_placement_end_date(tenant_id, placement_id, expected_date, db) -> bool
    - verify_placement_status(tenant_id, placement_id, expected_status, db) -> bool
    - verify_placement_note_exists(tenant_id, placement_id, note_id, db) -> bool
    - verify_charge_hold(tenant_id, billable_charge_id, db) -> bool
    - verify_charge_released(tenant_id, billable_charge_id, db) -> bool

Behavior under test:
  - Write functions POST/PUT the correct URL with the correct body.
  - BhRestToken is passed as a query parameter on every HTTP request.
  - WriteResult dataclass is returned with entity_type, entity_id, change_type, dry_run.
  - dry_run=True makes NO HTTP calls and returns WriteResult(dry_run=True).
  - 404 → BullhornNotFound; 401 → BullhornAuthError.
  - Verify functions call the appropriate GET and compare the field value.

All HTTP is mocked with respx. DB session and get_bh_session are mocked with
unittest.mock.AsyncMock — same pattern as test_bullhorn_ats.py.
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import respx


# ---------------------------------------------------------------------------
# Constants — mirrored from test_bullhorn_ats.py
# ---------------------------------------------------------------------------

TENANT_ID = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
PLACEMENT_ID = 123
BILLABLE_CHARGE_ID = 456
NOTE_ID = 789
REST_URL = "https://rest91.bullhornstaffing.com/rest-services/1234ABC"
BH_TOKEN = "test-bh-rest-token-xyz"

_GET_BH_SESSION_PATH = "src.bullhorn.ats.get_bh_session"


# ---------------------------------------------------------------------------
# Helpers — identical contract to test_bullhorn_ats.py
# ---------------------------------------------------------------------------


def _make_fake_bh_session():
    from src.bullhorn.auth import BhSession

    return BhSession(bh_rest_token=BH_TOKEN, rest_url=REST_URL)


def _make_db_session():
    db = MagicMock()
    db.execute = AsyncMock()
    return db


def _patch_get_bh_session(session=None):
    fake_session = session or _make_fake_bh_session()
    return patch(_GET_BH_SESSION_PATH, new=AsyncMock(return_value=fake_session))


# ---------------------------------------------------------------------------
# Shared response bodies
# ---------------------------------------------------------------------------


def _update_response(entity_type: str, entity_id: int, change_type: str = "UPDATE") -> dict:
    return {
        "changedEntityType": entity_type,
        "changedEntityId": entity_id,
        "changeType": change_type,
    }


def _placement_json(
    placement_id: int = PLACEMENT_ID,
    status: str = "Active",
    date_end: str = "2025-12-31",
) -> dict:
    """Minimal Bullhorn GET /entity/Placement response for verify tests."""
    return {
        "data": {
            "id": placement_id,
            "status": status,
            "dateBegin": "2025-01-06",
            "dateEnd": date_end,
            "employmentType": "Contract",
            "payRate": "35.00",
            "billRate": "55.00",
            "candidate": {
                "id": 1001,
                "firstName": "Jane",
                "lastName": "Doe",
                "phone": None,
                "email": "jane@example.com",
                "mobile": None,
            },
            "owner": None,
            "clientCorporation": {"id": 7, "name": "Acme Corp"},
        }
    }


# ===========================================================================
# update_placement_end_date
# ===========================================================================


@respx.mock
async def test_update_placement_end_date_success() -> None:
    """update_placement_end_date must POST to the Placement entity URL with
    the correct dateEnd body and return a WriteResult with the parsed entity info."""
    from src.bullhorn.ats import update_placement_end_date
    from src.bullhorn.models import WriteResult

    end_date = date(2026, 3, 31)
    route = respx.post(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(
            200,
            json=_update_response("Placement", PLACEMENT_ID),
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await update_placement_end_date(TENANT_ID, PLACEMENT_ID, end_date, db)

    assert route.called, "POST /entity/Placement/<id> was never called"
    assert isinstance(result, WriteResult)
    assert result.entity_type == "Placement"
    assert result.entity_id == PLACEMENT_ID
    assert result.change_type == "UPDATE"
    assert result.dry_run is False

    # Verify the request body contains the correct date
    sent_body = json.loads(route.calls.last.request.content)
    assert sent_body.get("dateEnd") == "2026-03-31", (
        f"Request body must contain dateEnd='2026-03-31', got {sent_body!r}"
    )


@respx.mock
async def test_update_placement_end_date_dry_run() -> None:
    """With dry_run=True, update_placement_end_date must make NO HTTP calls
    and return a WriteResult with dry_run=True."""
    from src.bullhorn.ats import update_placement_end_date
    from src.bullhorn.models import WriteResult

    end_date = date(2026, 3, 31)
    # Register a route — it must not be hit
    respx.post(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=_update_response("Placement", PLACEMENT_ID))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await update_placement_end_date(
            TENANT_ID, PLACEMENT_ID, end_date, db, dry_run=True
        )

    assert respx.calls.call_count == 0, (
        f"dry_run=True must make zero HTTP calls, got {respx.calls.call_count}"
    )
    assert isinstance(result, WriteResult)
    assert result.dry_run is True


@respx.mock
async def test_update_placement_end_date_404() -> None:
    """404 from Bullhorn must raise BullhornNotFound."""
    from src.bullhorn.ats import update_placement_end_date
    from src.bullhorn.exceptions import BullhornNotFound

    respx.post(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(404, json={"errorMessage": "Not found"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornNotFound):
            await update_placement_end_date(TENANT_ID, PLACEMENT_ID, date(2026, 3, 31), db)


@respx.mock
async def test_update_placement_end_date_401() -> None:
    """401 from Bullhorn must raise BullhornAuthError."""
    from src.bullhorn.ats import update_placement_end_date
    from src.bullhorn.exceptions import BullhornAuthError

    respx.post(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(401, json={"errorMessage": "Unauthorized"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornAuthError):
            await update_placement_end_date(TENANT_ID, PLACEMENT_ID, date(2026, 3, 31), db)


# ===========================================================================
# update_placement_status
# ===========================================================================


@respx.mock
async def test_update_placement_status_success() -> None:
    """update_placement_status must POST to the Placement entity URL with
    the correct status body and return a WriteResult."""
    from src.bullhorn.ats import update_placement_status
    from src.bullhorn.models import WriteResult

    route = respx.post(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(
            200,
            json=_update_response("Placement", PLACEMENT_ID),
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await update_placement_status(TENANT_ID, PLACEMENT_ID, "Completed", db)

    assert route.called, "POST /entity/Placement/<id> was never called"
    assert isinstance(result, WriteResult)
    assert result.entity_type == "Placement"
    assert result.entity_id == PLACEMENT_ID
    assert result.change_type == "UPDATE"
    assert result.dry_run is False

    sent_body = json.loads(route.calls.last.request.content)
    assert sent_body.get("status") == "Completed", (
        f"Request body must contain status='Completed', got {sent_body!r}"
    )


@respx.mock
async def test_update_placement_status_dry_run() -> None:
    """With dry_run=True, update_placement_status must make NO HTTP calls
    and return a WriteResult with dry_run=True."""
    from src.bullhorn.ats import update_placement_status
    from src.bullhorn.models import WriteResult

    respx.post(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=_update_response("Placement", PLACEMENT_ID))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await update_placement_status(
            TENANT_ID, PLACEMENT_ID, "Completed", db, dry_run=True
        )

    assert respx.calls.call_count == 0, (
        f"dry_run=True must make zero HTTP calls, got {respx.calls.call_count}"
    )
    assert isinstance(result, WriteResult)
    assert result.dry_run is True


@respx.mock
async def test_update_placement_status_404() -> None:
    """404 from Bullhorn must raise BullhornNotFound."""
    from src.bullhorn.ats import update_placement_status
    from src.bullhorn.exceptions import BullhornNotFound

    respx.post(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(404, json={"errorMessage": "Not found"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornNotFound):
            await update_placement_status(TENANT_ID, PLACEMENT_ID, "Completed", db)


@respx.mock
async def test_update_placement_status_401() -> None:
    """401 from Bullhorn must raise BullhornAuthError."""
    from src.bullhorn.ats import update_placement_status
    from src.bullhorn.exceptions import BullhornAuthError

    respx.post(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(401, json={"errorMessage": "Unauthorized"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornAuthError):
            await update_placement_status(TENANT_ID, PLACEMENT_ID, "Completed", db)


# ===========================================================================
# add_placement_note
# ===========================================================================


@respx.mock
async def test_add_placement_note_success() -> None:
    """add_placement_note must PUT to /entity/Note with the correct body
    and return a WriteResult with change_type=INSERT."""
    from src.bullhorn.ats import add_placement_note
    from src.bullhorn.models import WriteResult

    route = respx.put(f"{REST_URL}/entity/Note").mock(
        return_value=httpx.Response(
            200,
            json=_update_response("Note", NOTE_ID, change_type="INSERT"),
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await add_placement_note(
            TENANT_ID, PLACEMENT_ID, "Timesheet submitted late.", db
        )

    assert route.called, "PUT /entity/Note was never called"
    assert isinstance(result, WriteResult)
    assert result.entity_type == "Note"
    assert result.entity_id == NOTE_ID
    assert result.change_type == "INSERT"
    assert result.dry_run is False

    sent_body = json.loads(route.calls.last.request.content)
    assert sent_body.get("comments") == "Timesheet submitted late."
    assert sent_body.get("action") == "Note"
    assert sent_body.get("isDeleted") is False
    assert {"id": PLACEMENT_ID} in sent_body.get("placements", []), (
        f"placements list must include placement_id {PLACEMENT_ID}, got {sent_body!r}"
    )


@respx.mock
async def test_add_placement_note_dry_run() -> None:
    """With dry_run=True, add_placement_note must make NO HTTP calls
    and return a WriteResult with dry_run=True."""
    from src.bullhorn.ats import add_placement_note
    from src.bullhorn.models import WriteResult

    respx.put(f"{REST_URL}/entity/Note").mock(
        return_value=httpx.Response(200, json=_update_response("Note", NOTE_ID, "INSERT"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await add_placement_note(
            TENANT_ID, PLACEMENT_ID, "test note", db, dry_run=True
        )

    assert respx.calls.call_count == 0, (
        f"dry_run=True must make zero HTTP calls, got {respx.calls.call_count}"
    )
    assert isinstance(result, WriteResult)
    assert result.dry_run is True


@respx.mock
async def test_add_placement_note_404() -> None:
    """404 from Bullhorn must raise BullhornNotFound."""
    from src.bullhorn.ats import add_placement_note
    from src.bullhorn.exceptions import BullhornNotFound

    respx.put(f"{REST_URL}/entity/Note").mock(
        return_value=httpx.Response(404, json={"errorMessage": "Entity not found"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornNotFound):
            await add_placement_note(TENANT_ID, PLACEMENT_ID, "note body", db)


@respx.mock
async def test_add_placement_note_401() -> None:
    """401 from Bullhorn must raise BullhornAuthError."""
    from src.bullhorn.ats import add_placement_note
    from src.bullhorn.exceptions import BullhornAuthError

    respx.put(f"{REST_URL}/entity/Note").mock(
        return_value=httpx.Response(401, json={"errorMessage": "Unauthorized"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornAuthError):
            await add_placement_note(TENANT_ID, PLACEMENT_ID, "note body", db)


@respx.mock
async def test_add_placement_note_with_recruiter() -> None:
    """When recruiter_user_id is provided, the request body must include
    personReference: {id: <recruiter_user_id>}."""
    from src.bullhorn.ats import add_placement_note

    route = respx.put(f"{REST_URL}/entity/Note").mock(
        return_value=httpx.Response(
            200,
            json=_update_response("Note", NOTE_ID, "INSERT"),
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        await add_placement_note(
            TENANT_ID, PLACEMENT_ID, "note body", db, recruiter_user_id=42
        )

    sent_body = json.loads(route.calls.last.request.content)
    assert "personReference" in sent_body, (
        f"Body must contain personReference when recruiter_user_id is supplied. Got: {sent_body!r}"
    )
    assert sent_body["personReference"] == {"id": 42}, (
        f"personReference must be {{id: 42}}, got {sent_body['personReference']!r}"
    )


@respx.mock
async def test_add_placement_note_without_recruiter() -> None:
    """When recruiter_user_id is None (the default), the request body must
    NOT contain a personReference key."""
    from src.bullhorn.ats import add_placement_note

    route = respx.put(f"{REST_URL}/entity/Note").mock(
        return_value=httpx.Response(
            200,
            json=_update_response("Note", NOTE_ID, "INSERT"),
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        await add_placement_note(TENANT_ID, PLACEMENT_ID, "note body", db)

    sent_body = json.loads(route.calls.last.request.content)
    assert "personReference" not in sent_body, (
        f"Body must NOT contain personReference when recruiter_user_id is None. Got: {sent_body!r}"
    )


# ===========================================================================
# set_charge_hold
# ===========================================================================


@respx.mock
async def test_set_charge_hold_success() -> None:
    """set_charge_hold must POST to the BillableCharge entity URL with
    status=Hold and the reason in comments, returning a WriteResult."""
    from src.bullhorn.ats import set_charge_hold
    from src.bullhorn.models import WriteResult

    route = respx.post(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(
            200,
            json=_update_response("BillableCharge", BILLABLE_CHARGE_ID),
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await set_charge_hold(
            TENANT_ID, BILLABLE_CHARGE_ID, "Missing timesheet", db
        )

    assert route.called, "POST /entity/BillableCharge/<id> was never called"
    assert isinstance(result, WriteResult)
    assert result.entity_type == "BillableCharge"
    assert result.entity_id == BILLABLE_CHARGE_ID
    assert result.change_type == "UPDATE"
    assert result.dry_run is False

    sent_body = json.loads(route.calls.last.request.content)
    assert sent_body.get("status") == "Hold", (
        f"Body must contain status='Hold', got {sent_body!r}"
    )
    assert sent_body.get("comments") == "Missing timesheet", (
        f"Body must contain the reason in comments, got {sent_body!r}"
    )


@respx.mock
async def test_set_charge_hold_dry_run() -> None:
    """With dry_run=True, set_charge_hold must make NO HTTP calls
    and return a WriteResult with dry_run=True."""
    from src.bullhorn.ats import set_charge_hold
    from src.bullhorn.models import WriteResult

    respx.post(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(
            200, json=_update_response("BillableCharge", BILLABLE_CHARGE_ID)
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await set_charge_hold(
            TENANT_ID, BILLABLE_CHARGE_ID, "reason", db, dry_run=True
        )

    assert respx.calls.call_count == 0, (
        f"dry_run=True must make zero HTTP calls, got {respx.calls.call_count}"
    )
    assert isinstance(result, WriteResult)
    assert result.dry_run is True


@respx.mock
async def test_set_charge_hold_404() -> None:
    """404 from Bullhorn must raise BullhornNotFound."""
    from src.bullhorn.ats import set_charge_hold
    from src.bullhorn.exceptions import BullhornNotFound

    respx.post(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(404, json={"errorMessage": "Not found"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornNotFound):
            await set_charge_hold(TENANT_ID, BILLABLE_CHARGE_ID, "reason", db)


@respx.mock
async def test_set_charge_hold_401() -> None:
    """401 from Bullhorn must raise BullhornAuthError."""
    from src.bullhorn.ats import set_charge_hold
    from src.bullhorn.exceptions import BullhornAuthError

    respx.post(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(401, json={"errorMessage": "Unauthorized"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornAuthError):
            await set_charge_hold(TENANT_ID, BILLABLE_CHARGE_ID, "reason", db)


# ===========================================================================
# release_charge_hold
# ===========================================================================


@respx.mock
async def test_release_charge_hold_success() -> None:
    """release_charge_hold must POST to the BillableCharge entity URL with
    status=Active (no comments) and return a WriteResult."""
    from src.bullhorn.ats import release_charge_hold
    from src.bullhorn.models import WriteResult

    route = respx.post(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(
            200,
            json=_update_response("BillableCharge", BILLABLE_CHARGE_ID),
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await release_charge_hold(TENANT_ID, BILLABLE_CHARGE_ID, db)

    assert route.called, "POST /entity/BillableCharge/<id> was never called"
    assert isinstance(result, WriteResult)
    assert result.entity_type == "BillableCharge"
    assert result.entity_id == BILLABLE_CHARGE_ID
    assert result.change_type == "UPDATE"
    assert result.dry_run is False

    sent_body = json.loads(route.calls.last.request.content)
    assert sent_body.get("status") == "Active", (
        f"Body must contain status='Active' to release the hold, got {sent_body!r}"
    )


@respx.mock
async def test_release_charge_hold_dry_run() -> None:
    """With dry_run=True, release_charge_hold must make NO HTTP calls
    and return a WriteResult with dry_run=True."""
    from src.bullhorn.ats import release_charge_hold
    from src.bullhorn.models import WriteResult

    respx.post(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(
            200, json=_update_response("BillableCharge", BILLABLE_CHARGE_ID)
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await release_charge_hold(TENANT_ID, BILLABLE_CHARGE_ID, db, dry_run=True)

    assert respx.calls.call_count == 0, (
        f"dry_run=True must make zero HTTP calls, got {respx.calls.call_count}"
    )
    assert isinstance(result, WriteResult)
    assert result.dry_run is True


@respx.mock
async def test_release_charge_hold_404() -> None:
    """404 from Bullhorn must raise BullhornNotFound."""
    from src.bullhorn.ats import release_charge_hold
    from src.bullhorn.exceptions import BullhornNotFound

    respx.post(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(404, json={"errorMessage": "Not found"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornNotFound):
            await release_charge_hold(TENANT_ID, BILLABLE_CHARGE_ID, db)


@respx.mock
async def test_release_charge_hold_401() -> None:
    """401 from Bullhorn must raise BullhornAuthError."""
    from src.bullhorn.ats import release_charge_hold
    from src.bullhorn.exceptions import BullhornAuthError

    respx.post(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(401, json={"errorMessage": "Unauthorized"})
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        with pytest.raises(BullhornAuthError):
            await release_charge_hold(TENANT_ID, BILLABLE_CHARGE_ID, db)


# ===========================================================================
# verify_placement_end_date
# ===========================================================================


@respx.mock
async def test_verify_placement_end_date_true() -> None:
    """verify_placement_end_date must return True when the placement's
    dateEnd matches the expected_date."""
    from src.bullhorn.ats import verify_placement_end_date

    expected = date(2025, 12, 31)
    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=_placement_json(date_end="2025-12-31"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_placement_end_date(TENANT_ID, PLACEMENT_ID, expected, db)

    assert result is True, (
        f"verify_placement_end_date must return True when dates match, got {result!r}"
    )


@respx.mock
async def test_verify_placement_end_date_false() -> None:
    """verify_placement_end_date must return False when the placement's
    dateEnd does NOT match the expected_date."""
    from src.bullhorn.ats import verify_placement_end_date

    expected = date(2026, 6, 30)
    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=_placement_json(date_end="2025-12-31"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_placement_end_date(TENANT_ID, PLACEMENT_ID, expected, db)

    assert result is False, (
        f"verify_placement_end_date must return False when dates differ, got {result!r}"
    )


# ===========================================================================
# verify_placement_status
# ===========================================================================


@respx.mock
async def test_verify_placement_status_true() -> None:
    """verify_placement_status must return True when the placement's
    status matches expected_status."""
    from src.bullhorn.ats import verify_placement_status

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=_placement_json(status="Completed"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_placement_status(TENANT_ID, PLACEMENT_ID, "Completed", db)

    assert result is True, (
        f"verify_placement_status must return True when statuses match, got {result!r}"
    )


@respx.mock
async def test_verify_placement_status_false() -> None:
    """verify_placement_status must return False when the placement's
    status does NOT match expected_status."""
    from src.bullhorn.ats import verify_placement_status

    respx.get(f"{REST_URL}/entity/Placement/{PLACEMENT_ID}").mock(
        return_value=httpx.Response(200, json=_placement_json(status="Active"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_placement_status(TENANT_ID, PLACEMENT_ID, "Completed", db)

    assert result is False, (
        f"verify_placement_status must return False when statuses differ, got {result!r}"
    )


# ===========================================================================
# verify_placement_note_exists
# ===========================================================================


def _note_json(note_id: int = NOTE_ID, linked_placement_id: int = PLACEMENT_ID) -> dict:
    """Bullhorn GET /entity/Note/<id> response with linked placement."""
    return {
        "data": {
            "id": note_id,
            "placements": {"data": [{"id": linked_placement_id}]},
        }
    }


@respx.mock
async def test_verify_placement_note_exists_true() -> None:
    """verify_placement_note_exists must return True when the Note exists
    and lists the given placement_id in its placements collection."""
    from src.bullhorn.ats import verify_placement_note_exists

    respx.get(f"{REST_URL}/entity/Note/{NOTE_ID}").mock(
        return_value=httpx.Response(200, json=_note_json())
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_placement_note_exists(TENANT_ID, PLACEMENT_ID, NOTE_ID, db)

    assert result is True, (
        f"verify_placement_note_exists must return True when note links the placement, "
        f"got {result!r}"
    )


@respx.mock
async def test_verify_placement_note_exists_false() -> None:
    """verify_placement_note_exists must return False when the Note does NOT
    list the given placement_id in its placements collection."""
    from src.bullhorn.ats import verify_placement_note_exists

    different_placement_id = 9999
    respx.get(f"{REST_URL}/entity/Note/{NOTE_ID}").mock(
        return_value=httpx.Response(
            200, json=_note_json(linked_placement_id=different_placement_id)
        )
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_placement_note_exists(TENANT_ID, PLACEMENT_ID, NOTE_ID, db)

    assert result is False, (
        f"verify_placement_note_exists must return False when note is linked to a "
        f"different placement, got {result!r}"
    )


# ===========================================================================
# verify_charge_hold
# ===========================================================================


def _charge_json(charge_id: int = BILLABLE_CHARGE_ID, status: str = "Hold") -> dict:
    """Bullhorn GET /entity/BillableCharge/<id> response."""
    return {
        "data": {
            "id": charge_id,
            "status": status,
            "comments": "some reason",
        }
    }


@respx.mock
async def test_verify_charge_hold_true() -> None:
    """verify_charge_hold must return True when the BillableCharge status is Hold."""
    from src.bullhorn.ats import verify_charge_hold

    respx.get(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(200, json=_charge_json(status="Hold"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_charge_hold(TENANT_ID, BILLABLE_CHARGE_ID, db)

    assert result is True, (
        f"verify_charge_hold must return True when status is Hold, got {result!r}"
    )


@respx.mock
async def test_verify_charge_hold_false() -> None:
    """verify_charge_hold must return False when the BillableCharge status is NOT Hold."""
    from src.bullhorn.ats import verify_charge_hold

    respx.get(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(200, json=_charge_json(status="Active"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_charge_hold(TENANT_ID, BILLABLE_CHARGE_ID, db)

    assert result is False, (
        f"verify_charge_hold must return False when status is not Hold, got {result!r}"
    )


# ===========================================================================
# verify_charge_released
# ===========================================================================


@respx.mock
async def test_verify_charge_released_true() -> None:
    """verify_charge_released must return True when the BillableCharge
    status is Active (not Hold)."""
    from src.bullhorn.ats import verify_charge_released

    respx.get(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(200, json=_charge_json(status="Active"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_charge_released(TENANT_ID, BILLABLE_CHARGE_ID, db)

    assert result is True, (
        f"verify_charge_released must return True when status is Active, got {result!r}"
    )


@respx.mock
async def test_verify_charge_released_false() -> None:
    """verify_charge_released must return False when the BillableCharge
    status is still Hold."""
    from src.bullhorn.ats import verify_charge_released

    respx.get(f"{REST_URL}/entity/BillableCharge/{BILLABLE_CHARGE_ID}").mock(
        return_value=httpx.Response(200, json=_charge_json(status="Hold"))
    )

    db = _make_db_session()
    with _patch_get_bh_session():
        result = await verify_charge_released(TENANT_ID, BILLABLE_CHARGE_ID, db)

    assert result is False, (
        f"verify_charge_released must return False when status is still Hold, got {result!r}"
    )
