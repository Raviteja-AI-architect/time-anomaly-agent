"""Bullhorn BH1 ATS REST API gateway.

This is the ONLY place in the codebase that talks to Bullhorn ATS.
All other modules import from here — never instantiate an httpx client elsewhere.
"""

from src.bullhorn.ats import get_placement, get_placement_timesheets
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
    # Gateway functions
    "get_placement",
    "get_placement_timesheets",
]
