"""Bullhorn BH1 ATS REST API gateway.

This is the ONLY place in the codebase that talks to Bullhorn ATS.
All other modules import from here — never instantiate an httpx client elsewhere.
"""

from src.bullhorn.ats import (
    add_placement_note,
    get_placement,
    get_placement_timesheets,
    release_charge_hold,
    set_charge_hold,
    update_placement_end_date,
    update_placement_status,
    verify_charge_hold,
    verify_charge_released,
    verify_placement_end_date,
    verify_placement_note_exists,
    verify_placement_status,
)
from src.bullhorn.auth import BhSession, get_bh_session, refresh_token
from src.bullhorn.crypto import decrypt_credentials, encrypt_credentials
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
    PlacementStatus,
    Timesheet,
    WriteResult,
)

__all__ = [
    # Auth
    "BhSession",
    "get_bh_session",
    "refresh_token",
    # Crypto
    "decrypt_credentials",
    "encrypt_credentials",
    # Exceptions
    "BullhornAuthError",
    "BullhornNotFound",
    "BullhornRateLimited",
    "BullhornServerError",
    "BullhornValidationError",
    # Models
    "BullhornUser",
    "Candidate",
    "ClientCorporation",
    "Placement",
    "PlacementStatus",
    "Timesheet",
    "WriteResult",
    # Gateway functions — reads
    "get_placement",
    "get_placement_timesheets",
    # Gateway functions — writes (Phase 4c)
    "update_placement_end_date",
    "update_placement_status",
    "add_placement_note",
    "set_charge_hold",
    "release_charge_hold",
    # Gateway functions — verify read-backs (Phase 4c)
    "verify_placement_end_date",
    "verify_placement_status",
    "verify_placement_note_exists",
    "verify_charge_hold",
    "verify_charge_released",
]
