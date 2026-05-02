"""Bullhorn BH1 ATS REST API gateway.

This is the ONLY place in the codebase that talks to Bullhorn ATS.
All other modules import from here — never instantiate an httpx client elsewhere.
"""

from src.bullhorn.auth import BhSession, get_bh_session, refresh_token
from src.bullhorn.crypto import decrypt_credentials, encrypt_credentials
from src.bullhorn.exceptions import (
    BullhornAuthError,
    BullhornNotFound,
    BullhornRateLimited,
    BullhornServerError,
    BullhornValidationError,
)

__all__ = [
    "BhSession",
    "get_bh_session",
    "refresh_token",
    "decrypt_credentials",
    "encrypt_credentials",
    "BullhornAuthError",
    "BullhornNotFound",
    "BullhornRateLimited",
    "BullhornServerError",
    "BullhornValidationError",
]
