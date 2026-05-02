"""Typed dataclasses for the Bullhorn BH1 ATS REST API gateway.

All dataclasses are frozen=True — they are value objects returned by gateway
functions and must never be mutated by callers.

Parsing helpers (_parse_date, _parse_decimal, _parse_datetime) handle the
quirks Bullhorn introduces:
  - Dates come back as "YYYY-MM-DD" strings.
  - Decimals can be strings ("35.00") OR JSON numbers (35.0 / 35).
  - Timestamps come back as epoch milliseconds (integer) OR as ISO 8601 strings
    depending on the endpoint (query vs entity).  Both forms are handled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import StrEnum


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class PlacementStatus(StrEnum):
    Active = "Active"
    Completed = "Completed"
    Terminated = "Terminated"
    Resigned = "Resigned"
    # NOTE: exact strings TBD — will be verified via GET /meta/Placement in Phase 4d
    # and updated if sandbox returns different values


# ---------------------------------------------------------------------------
# Nested sub-entities
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    id: int
    first_name: str
    last_name: str
    phone: str | None
    email: str | None
    mobile: str | None


@dataclass(frozen=True)
class BullhornUser:
    id: int
    first_name: str
    last_name: str
    email: str | None


@dataclass(frozen=True)
class ClientCorporation:
    id: int
    name: str


# ---------------------------------------------------------------------------
# Primary entities
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Placement:
    id: int
    status: str
    date_begin: date
    date_end: date | None
    employment_type: str | None
    pay_rate: Decimal | None
    bill_rate: Decimal | None
    candidate: Candidate
    owner: BullhornUser | None
    client_corporation: ClientCorporation


@dataclass(frozen=True)
class Timesheet:
    id: int
    placement_id: int
    candidate_id: int
    end_date: date
    hours_worked: Decimal
    approval_status: str
    processing_status: str
    date_last_modified: datetime
    last_timesheet_version_id: int | None
    external_id: str | None


@dataclass(frozen=True)
class WriteResult:
    entity_type: str
    entity_id: int
    change_type: str
    dry_run: bool = field(default=False)


# ---------------------------------------------------------------------------
# Parsing helpers (used by ats.py)
# ---------------------------------------------------------------------------


def _parse_date(val: str | None) -> date | None:
    """Parse a Bullhorn date string "YYYY-MM-DD" into a datetime.date.

    Returns None when val is None or empty.
    """
    if not val:
        return None
    return date.fromisoformat(val)


def _parse_decimal(val: str | int | float | None) -> Decimal | None:
    """Parse a Bullhorn decimal field to Decimal.

    Bullhorn returns BigDecimal fields as JSON strings in some contexts and as
    JSON numbers in others.  Both forms are handled.  Returns None when val is
    None.
    """
    if val is None:
        return None
    return Decimal(str(val))


def _parse_datetime(val: str | int | None) -> datetime:
    """Parse a Bullhorn timestamp to an aware datetime (UTC).

    Bullhorn uses two formats depending on the endpoint:
      - Epoch milliseconds as an integer: 1736589600000
      - ISO 8601 string: "2025-01-11T09:00:00Z"

    Always returns a timezone-aware datetime in UTC.  Raises ValueError if val
    is None or cannot be parsed — callers that need a fallback should handle
    the exception or supply a default.
    """
    if val is None:
        raise ValueError("_parse_datetime received None — caller must supply a non-None value")

    if isinstance(val, int):
        # Epoch milliseconds
        return datetime.fromtimestamp(val / 1000.0, tz=timezone.utc)

    # String — try ISO 8601 (with or without Z suffix)
    iso = val.replace("Z", "+00:00")
    return datetime.fromisoformat(iso)
