"""Typed exception classes for the Bullhorn BH1 ATS REST API gateway.

Every error condition raised by gateway functions uses one of these types so
callers can catch specific failure modes without inspecting raw HTTP status
codes or string messages.
"""

from __future__ import annotations


class BullhornAuthError(Exception):
    """Raised when Bullhorn authentication or token refresh fails.

    Covers: invalid credentials, expired refresh token, 401 on any auth step.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


class BullhornNotFound(Exception):
    """Raised when a Bullhorn entity lookup returns 404."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class BullhornRateLimited(Exception):
    """Raised when Bullhorn returns 429 Too Many Requests after retries."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class BullhornServerError(Exception):
    """Raised when Bullhorn returns a 5xx error after all retries are exhausted."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class BullhornValidationError(Exception):
    """Raised when Bullhorn returns 400 Bad Request (validation failure)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
