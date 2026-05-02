"""Unit tests for src/bullhorn/exceptions.py

Spec: Phase 4a — five typed exception classes that wrap Bullhorn API error conditions.

Behaviour under test:
  - All five classes are importable from src.bullhorn.exceptions
  - Each is a subclass of Exception (catchable as Exception)
  - Each carries a string message passed at construction time
  - Each exception class is a distinct type (catching one does not catch another)
"""

from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# Test 1 — all five classes import without error
# ---------------------------------------------------------------------------


def test_all_exception_classes_importable() -> None:
    """All five exception classes must be importable from src.bullhorn.exceptions."""
    from src.bullhorn.exceptions import (  # noqa: F401
        BullhornAuthError,
        BullhornNotFound,
        BullhornRateLimited,
        BullhornServerError,
        BullhornValidationError,
    )


# ---------------------------------------------------------------------------
# Test 2 — each exception is a subclass of Exception
# ---------------------------------------------------------------------------


def test_bullhorn_auth_error_is_exception() -> None:
    from src.bullhorn.exceptions import BullhornAuthError

    assert issubclass(BullhornAuthError, Exception), (
        "BullhornAuthError must be a subclass of Exception"
    )


def test_bullhorn_not_found_is_exception() -> None:
    from src.bullhorn.exceptions import BullhornNotFound

    assert issubclass(BullhornNotFound, Exception), (
        "BullhornNotFound must be a subclass of Exception"
    )


def test_bullhorn_rate_limited_is_exception() -> None:
    from src.bullhorn.exceptions import BullhornRateLimited

    assert issubclass(BullhornRateLimited, Exception), (
        "BullhornRateLimited must be a subclass of Exception"
    )


def test_bullhorn_server_error_is_exception() -> None:
    from src.bullhorn.exceptions import BullhornServerError

    assert issubclass(BullhornServerError, Exception), (
        "BullhornServerError must be a subclass of Exception"
    )


def test_bullhorn_validation_error_is_exception() -> None:
    from src.bullhorn.exceptions import BullhornValidationError

    assert issubclass(BullhornValidationError, Exception), (
        "BullhornValidationError must be a subclass of Exception"
    )


# ---------------------------------------------------------------------------
# Test 3 — each exception carries a string message
# ---------------------------------------------------------------------------


def test_bullhorn_auth_error_carries_message() -> None:
    from src.bullhorn.exceptions import BullhornAuthError

    exc = BullhornAuthError("invalid credentials")
    assert str(exc) == "invalid credentials", (
        f"BullhornAuthError message mismatch: got {str(exc)!r}"
    )


def test_bullhorn_not_found_carries_message() -> None:
    from src.bullhorn.exceptions import BullhornNotFound

    exc = BullhornNotFound("placement 999 not found")
    assert str(exc) == "placement 999 not found", (
        f"BullhornNotFound message mismatch: got {str(exc)!r}"
    )


def test_bullhorn_rate_limited_carries_message() -> None:
    from src.bullhorn.exceptions import BullhornRateLimited

    exc = BullhornRateLimited("too many requests")
    assert str(exc) == "too many requests", (
        f"BullhornRateLimited message mismatch: got {str(exc)!r}"
    )


def test_bullhorn_server_error_carries_message() -> None:
    from src.bullhorn.exceptions import BullhornServerError

    exc = BullhornServerError("503 Service Unavailable")
    assert str(exc) == "503 Service Unavailable", (
        f"BullhornServerError message mismatch: got {str(exc)!r}"
    )


def test_bullhorn_validation_error_carries_message() -> None:
    from src.bullhorn.exceptions import BullhornValidationError

    exc = BullhornValidationError("field dateEnd is required")
    assert str(exc) == "field dateEnd is required", (
        f"BullhornValidationError message mismatch: got {str(exc)!r}"
    )


# ---------------------------------------------------------------------------
# Test 4 — each exception can be raised and caught as Exception
# ---------------------------------------------------------------------------


def test_bullhorn_auth_error_can_be_raised_and_caught() -> None:
    from src.bullhorn.exceptions import BullhornAuthError

    with pytest.raises(Exception):
        raise BullhornAuthError("auth failed")


def test_bullhorn_not_found_can_be_raised_and_caught() -> None:
    from src.bullhorn.exceptions import BullhornNotFound

    with pytest.raises(Exception):
        raise BullhornNotFound("not found")


def test_bullhorn_rate_limited_can_be_raised_and_caught() -> None:
    from src.bullhorn.exceptions import BullhornRateLimited

    with pytest.raises(Exception):
        raise BullhornRateLimited("rate limited")


def test_bullhorn_server_error_can_be_raised_and_caught() -> None:
    from src.bullhorn.exceptions import BullhornServerError

    with pytest.raises(Exception):
        raise BullhornServerError("server error")


def test_bullhorn_validation_error_can_be_raised_and_caught() -> None:
    from src.bullhorn.exceptions import BullhornValidationError

    with pytest.raises(Exception):
        raise BullhornValidationError("validation error")


# ---------------------------------------------------------------------------
# Test 5 — each exception can be caught by its own specific type
# ---------------------------------------------------------------------------


def test_bullhorn_auth_error_caught_by_own_type() -> None:
    from src.bullhorn.exceptions import BullhornAuthError

    with pytest.raises(BullhornAuthError):
        raise BullhornAuthError("specific auth error")


def test_bullhorn_not_found_caught_by_own_type() -> None:
    from src.bullhorn.exceptions import BullhornNotFound

    with pytest.raises(BullhornNotFound):
        raise BullhornNotFound("specific not found")


def test_bullhorn_rate_limited_caught_by_own_type() -> None:
    from src.bullhorn.exceptions import BullhornRateLimited

    with pytest.raises(BullhornRateLimited):
        raise BullhornRateLimited("specific rate limited")


def test_bullhorn_server_error_caught_by_own_type() -> None:
    from src.bullhorn.exceptions import BullhornServerError

    with pytest.raises(BullhornServerError):
        raise BullhornServerError("specific server error")


def test_bullhorn_validation_error_caught_by_own_type() -> None:
    from src.bullhorn.exceptions import BullhornValidationError

    with pytest.raises(BullhornValidationError):
        raise BullhornValidationError("specific validation error")


# ---------------------------------------------------------------------------
# Test 6 — exception classes are distinct types (catching one misses another)
# ---------------------------------------------------------------------------


def test_exception_classes_are_distinct_types() -> None:
    """Each class is a separate type. Catching BullhornNotFound does not
    catch BullhornAuthError."""
    from src.bullhorn.exceptions import BullhornAuthError, BullhornNotFound

    caught_wrong = False
    try:
        raise BullhornAuthError("auth problem")
    except BullhornNotFound:
        caught_wrong = True
    except BullhornAuthError:
        pass

    assert not caught_wrong, (
        "BullhornNotFound should not catch a BullhornAuthError — they are distinct types"
    )
