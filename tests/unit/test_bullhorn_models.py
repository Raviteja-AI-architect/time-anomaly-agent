"""Unit tests for src/bullhorn/models.py

Spec: Phase 4b — typed frozen dataclasses for the Bullhorn BH1 ATS gateway.

Behavior under test:
  - Every dataclass is importable from src.bullhorn.models
  - Every dataclass is frozen (FrozenInstanceError on mutation)
  - Placement correctly nests Candidate, BullhornUser, ClientCorporation
  - Timesheet.hours_worked accepts Decimal
  - WriteResult.dry_run defaults to False
  - PlacementStatus StrEnum has Active, Completed, Terminated, Resigned members
  - Date fields accept datetime.date objects (not strings)
"""

from __future__ import annotations

import pytest
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timezone
from decimal import Decimal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_candidate(**kwargs):
    from src.bullhorn.models import Candidate

    defaults = dict(
        id=1001,
        first_name="Jane",
        last_name="Doe",
        phone="555-111-2222",
        email="jane.doe@example.com",
        mobile="555-333-4444",
    )
    defaults.update(kwargs)
    return Candidate(**defaults)


def _make_bh_user(**kwargs):
    from src.bullhorn.models import BullhornUser

    defaults = dict(
        id=42,
        first_name="Recruiter",
        last_name="Smith",
        email="recruiter.smith@agency.com",
    )
    defaults.update(kwargs)
    return BullhornUser(**defaults)


def _make_client_corp(**kwargs):
    from src.bullhorn.models import ClientCorporation

    defaults = dict(id=7, name="Acme Corp")
    defaults.update(kwargs)
    return ClientCorporation(**defaults)


def _make_placement(**kwargs):
    from src.bullhorn.models import Placement

    defaults = dict(
        id=123,
        status="Placed",
        date_begin=date(2025, 1, 6),
        date_end=date(2025, 12, 31),
        employment_type="Contract",
        pay_rate=Decimal("35.00"),
        bill_rate=Decimal("55.00"),
        candidate=_make_candidate(),
        owner=_make_bh_user(),
        client_corporation=_make_client_corp(),
    )
    defaults.update(kwargs)
    return Placement(**defaults)


def _make_timesheet(**kwargs):
    from src.bullhorn.models import Timesheet

    defaults = dict(
        id=456,
        placement_id=123,
        candidate_id=1001,
        end_date=date(2025, 1, 10),
        hours_worked=Decimal("40.00"),
        approval_status="Approved",
        processing_status="Completed",
        date_last_modified=datetime(2025, 1, 11, 9, 0, 0, tzinfo=timezone.utc),
        last_timesheet_version_id=789,
        external_id="EXT-001",
    )
    defaults.update(kwargs)
    return Timesheet(**defaults)


# ---------------------------------------------------------------------------
# Candidate
# ---------------------------------------------------------------------------


def test_candidate_is_importable() -> None:
    """Candidate must be importable from src.bullhorn.models."""
    from src.bullhorn.models import Candidate  # noqa: F401


def test_candidate_fields_are_set() -> None:
    """Candidate fields must be stored exactly as supplied."""
    c = _make_candidate()
    assert c.id == 1001
    assert c.first_name == "Jane"
    assert c.last_name == "Doe"
    assert c.phone == "555-111-2222"
    assert c.email == "jane.doe@example.com"
    assert c.mobile == "555-333-4444"


def test_candidate_is_frozen() -> None:
    """Candidate must be a frozen dataclass — assignment raises FrozenInstanceError."""
    c = _make_candidate()
    with pytest.raises(FrozenInstanceError):
        c.first_name = "Mutated"  # type: ignore[misc]


def test_candidate_phone_email_mobile_can_be_none() -> None:
    """phone, email, and mobile are all Optional — None must be accepted."""
    c = _make_candidate(phone=None, email=None, mobile=None)
    assert c.phone is None
    assert c.email is None
    assert c.mobile is None


# ---------------------------------------------------------------------------
# BullhornUser
# ---------------------------------------------------------------------------


def test_bullhorn_user_is_importable() -> None:
    from src.bullhorn.models import BullhornUser  # noqa: F401


def test_bullhorn_user_fields_are_set() -> None:
    u = _make_bh_user()
    assert u.id == 42
    assert u.first_name == "Recruiter"
    assert u.last_name == "Smith"
    assert u.email == "recruiter.smith@agency.com"


def test_bullhorn_user_is_frozen() -> None:
    u = _make_bh_user()
    with pytest.raises(FrozenInstanceError):
        u.email = "changed@example.com"  # type: ignore[misc]


def test_bullhorn_user_email_can_be_none() -> None:
    u = _make_bh_user(email=None)
    assert u.email is None


# ---------------------------------------------------------------------------
# ClientCorporation
# ---------------------------------------------------------------------------


def test_client_corporation_is_importable() -> None:
    from src.bullhorn.models import ClientCorporation  # noqa: F401


def test_client_corporation_fields_are_set() -> None:
    cc = _make_client_corp()
    assert cc.id == 7
    assert cc.name == "Acme Corp"


def test_client_corporation_is_frozen() -> None:
    cc = _make_client_corp()
    with pytest.raises(FrozenInstanceError):
        cc.name = "Changed Corp"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def test_placement_is_importable() -> None:
    from src.bullhorn.models import Placement  # noqa: F401


def test_placement_fields_are_set() -> None:
    p = _make_placement()
    assert p.id == 123
    assert p.status == "Placed"
    assert p.date_begin == date(2025, 1, 6)
    assert p.date_end == date(2025, 12, 31)
    assert p.employment_type == "Contract"
    assert p.pay_rate == Decimal("35.00")
    assert p.bill_rate == Decimal("55.00")


def test_placement_is_frozen() -> None:
    p = _make_placement()
    with pytest.raises(FrozenInstanceError):
        p.status = "Terminated"  # type: ignore[misc]


def test_placement_nests_candidate() -> None:
    """Placement.candidate must be a Candidate instance with correct fields."""
    from src.bullhorn.models import Candidate

    p = _make_placement()
    assert isinstance(p.candidate, Candidate)
    assert p.candidate.id == 1001
    assert p.candidate.first_name == "Jane"


def test_placement_nests_owner_as_bullhorn_user() -> None:
    """Placement.owner must be a BullhornUser instance (or None)."""
    from src.bullhorn.models import BullhornUser

    p = _make_placement()
    assert isinstance(p.owner, BullhornUser)
    assert p.owner.id == 42


def test_placement_owner_can_be_none() -> None:
    """Placement.owner is Optional — None must be accepted."""
    p = _make_placement(owner=None)
    assert p.owner is None


def test_placement_nests_client_corporation() -> None:
    """Placement.client_corporation must be a ClientCorporation instance."""
    from src.bullhorn.models import ClientCorporation

    p = _make_placement()
    assert isinstance(p.client_corporation, ClientCorporation)
    assert p.client_corporation.name == "Acme Corp"


def test_placement_date_end_can_be_none() -> None:
    """Placement.date_end is Optional — None must be accepted for open-ended placements."""
    p = _make_placement(date_end=None)
    assert p.date_end is None


def test_placement_pay_rate_bill_rate_can_be_none() -> None:
    """pay_rate and bill_rate are Optional Decimal — None must be accepted."""
    p = _make_placement(pay_rate=None, bill_rate=None)
    assert p.pay_rate is None
    assert p.bill_rate is None


def test_placement_date_begin_accepts_date_object() -> None:
    """date_begin must accept a datetime.date object, not just a string."""
    d = date(2024, 6, 15)
    p = _make_placement(date_begin=d)
    assert p.date_begin == d
    assert isinstance(p.date_begin, date)


# ---------------------------------------------------------------------------
# Timesheet
# ---------------------------------------------------------------------------


def test_timesheet_is_importable() -> None:
    from src.bullhorn.models import Timesheet  # noqa: F401


def test_timesheet_fields_are_set() -> None:
    ts = _make_timesheet()
    assert ts.id == 456
    assert ts.placement_id == 123
    assert ts.candidate_id == 1001
    assert ts.end_date == date(2025, 1, 10)
    assert ts.hours_worked == Decimal("40.00")
    assert ts.approval_status == "Approved"
    assert ts.processing_status == "Completed"
    assert ts.last_timesheet_version_id == 789
    assert ts.external_id == "EXT-001"


def test_timesheet_is_frozen() -> None:
    ts = _make_timesheet()
    with pytest.raises(FrozenInstanceError):
        ts.hours_worked = Decimal("0")  # type: ignore[misc]


def test_timesheet_hours_worked_accepts_decimal() -> None:
    """hours_worked must accept a Decimal value."""
    ts = _make_timesheet(hours_worked=Decimal("37.50"))
    assert ts.hours_worked == Decimal("37.50")
    assert isinstance(ts.hours_worked, Decimal)


def test_timesheet_end_date_accepts_date_object() -> None:
    """end_date must accept a datetime.date object."""
    d = date(2025, 3, 28)
    ts = _make_timesheet(end_date=d)
    assert ts.end_date == d
    assert isinstance(ts.end_date, date)


def test_timesheet_last_timesheet_version_id_can_be_none() -> None:
    ts = _make_timesheet(last_timesheet_version_id=None)
    assert ts.last_timesheet_version_id is None


def test_timesheet_external_id_can_be_none() -> None:
    ts = _make_timesheet(external_id=None)
    assert ts.external_id is None


def test_timesheet_date_last_modified_accepts_datetime() -> None:
    """date_last_modified must accept a datetime object (with timezone)."""
    dt = datetime(2025, 4, 1, 12, 30, 0, tzinfo=timezone.utc)
    ts = _make_timesheet(date_last_modified=dt)
    assert ts.date_last_modified == dt
    assert isinstance(ts.date_last_modified, datetime)


# ---------------------------------------------------------------------------
# WriteResult
# ---------------------------------------------------------------------------


def test_write_result_is_importable() -> None:
    from src.bullhorn.models import WriteResult  # noqa: F401


def test_write_result_fields_are_set() -> None:
    from src.bullhorn.models import WriteResult

    wr = WriteResult(entity_type="Placement", entity_id=123, change_type="UPDATE")
    assert wr.entity_type == "Placement"
    assert wr.entity_id == 123
    assert wr.change_type == "UPDATE"


def test_write_result_dry_run_defaults_to_false() -> None:
    """WriteResult.dry_run must default to False when not supplied."""
    from src.bullhorn.models import WriteResult

    wr = WriteResult(entity_type="Placement", entity_id=123, change_type="INSERT")
    assert wr.dry_run is False, (
        f"WriteResult.dry_run must default to False, got {wr.dry_run!r}"
    )


def test_write_result_dry_run_can_be_set_true() -> None:
    from src.bullhorn.models import WriteResult

    wr = WriteResult(entity_type="Note", entity_id=99, change_type="INSERT", dry_run=True)
    assert wr.dry_run is True


def test_write_result_is_frozen() -> None:
    from src.bullhorn.models import WriteResult

    wr = WriteResult(entity_type="Placement", entity_id=1, change_type="UPDATE")
    with pytest.raises(FrozenInstanceError):
        wr.entity_id = 999  # type: ignore[misc]


# ---------------------------------------------------------------------------
# PlacementStatus
# ---------------------------------------------------------------------------


def test_placement_status_is_importable() -> None:
    from src.bullhorn.models import PlacementStatus  # noqa: F401


def test_placement_status_has_placed_member() -> None:
    """'Active' is NOT a valid Bullhorn status — confirmed via GET /meta/Placement (Phase 4d).
    The live enum is: Submitted, Approved, Placed, Rejected, Resubmitted, Completed, Terminated, Archive.
    """
    from src.bullhorn.models import PlacementStatus

    assert hasattr(PlacementStatus, "Placed"), "PlacementStatus must have a 'Placed' member"
    assert PlacementStatus.Placed == "Placed"


def test_placement_status_has_submitted_member() -> None:
    from src.bullhorn.models import PlacementStatus

    assert hasattr(PlacementStatus, "Submitted")
    assert PlacementStatus.Submitted == "Submitted"


def test_placement_status_has_completed_member() -> None:
    from src.bullhorn.models import PlacementStatus

    assert hasattr(PlacementStatus, "Completed")
    assert PlacementStatus.Completed == "Completed"


def test_placement_status_has_terminated_member() -> None:
    from src.bullhorn.models import PlacementStatus

    assert hasattr(PlacementStatus, "Terminated")
    assert PlacementStatus.Terminated == "Terminated"


def test_placement_status_has_archive_member() -> None:
    """'Resigned' is NOT in the sandbox enum; 'Archive' is the soft-delete equivalent."""
    from src.bullhorn.models import PlacementStatus

    assert hasattr(PlacementStatus, "Archive")
    assert PlacementStatus.Archive == "Archive"


def test_placement_status_is_str_enum() -> None:
    """PlacementStatus must be a StrEnum so its values compare equal to plain strings."""
    from src.bullhorn.models import PlacementStatus

    assert isinstance(PlacementStatus.Placed, str), (
        "PlacementStatus members must be str instances (StrEnum)"
    )
    # Must work in a string context without calling .value
    assert PlacementStatus.Placed == "Placed"
    assert PlacementStatus.Completed == "Completed"
