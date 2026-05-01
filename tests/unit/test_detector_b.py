"""Unit tests for the B (unapproved time) detector stub.

Spec reference: docs/brd/detector-spec.md — Group B.

Status: BRD section for Group B is incomplete. The detector is a deliberate
stub that raises NotImplementedError until the BRD is finalised.

These three tests document the contract for the stub so that:
  1. Any accidental silent implementation is caught immediately.
  2. The NotImplementedError message carries a BRD reference so the next
     developer knows this is a spec gap, not a coding mistake.
  3. The function signature is correct (async coroutine) so it slots into
     the run_detectors node without a refactor when the BRD is ready.

No DB, no mocks — pure structural / behavioural assertions.
"""

from __future__ import annotations

import inspect
import uuid
from datetime import date
from unittest.mock import MagicMock

import pytest

from src.agent.detectors.types import DetectContext, TimeAnomalyConfig


# ---------------------------------------------------------------------------
# Shared fixture helpers
# ---------------------------------------------------------------------------


def _make_ctx() -> DetectContext:
    """Minimal DetectContext with a mock session — no DB needed."""
    return DetectContext(
        tenant_id=uuid.uuid4(),
        as_of_date=date(2025, 4, 27),
        config=TimeAnomalyConfig(),
        session=MagicMock(),
    )


# ---------------------------------------------------------------------------
# Test 1 — calling detect_b raises NotImplementedError
# ---------------------------------------------------------------------------


async def test_b_raises_not_implemented() -> None:
    """detect_b must raise NotImplementedError because the BRD section is incomplete.

    The stub must never silently return an empty list — that would make it
    indistinguishable from a real detector that found no anomalies.
    """
    from src.agent.detectors.b import detect_b

    ctx = _make_ctx()
    placement_id = uuid.uuid4()

    with pytest.raises(NotImplementedError):
        await detect_b(ctx, placement_id)


# ---------------------------------------------------------------------------
# Test 2 — the error message contains a BRD reference
# ---------------------------------------------------------------------------


async def test_b_error_message_contains_brd_reference() -> None:
    """The NotImplementedError message must contain the string 'BRD'.

    A bare NotImplementedError with no context looks like a coding accident.
    The BRD tag tells the next developer that the omission is intentional and
    points them to the correct document to consult.
    """
    from src.agent.detectors.b import detect_b

    ctx = _make_ctx()
    placement_id = uuid.uuid4()

    with pytest.raises(NotImplementedError) as exc_info:
        await detect_b(ctx, placement_id)

    assert "BRD" in str(exc_info.value), (
        "NotImplementedError message must reference 'BRD' so it is clear this "
        "is a spec gap, not a coding mistake. "
        f"Actual message: {exc_info.value!r}"
    )


# ---------------------------------------------------------------------------
# Test 3 — detect_b is an async coroutine function
# ---------------------------------------------------------------------------


def test_b_is_async() -> None:
    """detect_b must be declared as an async function (coroutine).

    The run_detectors node awaits every detector uniformly. A synchronous
    detect_b would break the node without a type error at import time.
    """
    from src.agent.detectors.b import detect_b

    assert inspect.iscoroutinefunction(detect_b), (
        "detect_b must be an async def coroutine function. "
        f"inspect.iscoroutinefunction returned False for {detect_b!r}."
    )
