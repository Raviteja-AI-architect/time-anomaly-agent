"""Unit tests for the SLA timer helper.

Spec reference: CLAUDE.md — src/worker/ SQS SLA timer worker.

Function under test:
    src.agent.timers.schedule_sla_timer(
        alert_id: UUID, fire_at: datetime, *, tenant_id: UUID
    ) -> None

Behaviour contract:
  - Calls boto3 SQS send_message with the correct QueueUrl and MessageBody.
  - MessageBody is valid JSON containing 'alert_id', 'tenant_id' (both str UUIDs)
    and 'fire_at' (ISO-format datetime string).
  - Uses DelaySeconds=0 — the worker handles scheduling, not the queue attribute.
  - Reads QueueUrl from env var SLA_TIMER_QUEUE_URL; defaults to localstack URL
    containing 'sla-timer' when the env var is absent.
  - boto3 is synchronous; the implementation wraps it in run_in_executor so it
    does not block the event loop.  Tests patch at the boto3 level and verify
    send_message is called with the right arguments regardless of executor plumbing.

All tests are pure unit tests — no Postgres, no real AWS.
"""

from __future__ import annotations

import inspect
import json
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def alert_id() -> uuid.UUID:
    return uuid.UUID("12345678-1234-5678-1234-567812345678")


@pytest.fixture()
def tenant_id() -> uuid.UUID:
    return uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


@pytest.fixture()
def fire_at() -> datetime:
    return datetime(2026, 5, 10, 14, 30, 0, tzinfo=timezone.utc)


@pytest.fixture()
def mock_sqs_client() -> MagicMock:
    """A MagicMock standing in for the boto3 SQS client."""
    client = MagicMock()
    client.send_message = MagicMock(return_value={"MessageId": "fake-msg-id"})
    return client


# ---------------------------------------------------------------------------
# Helper: run the function with a patched boto3.client
# ---------------------------------------------------------------------------


_TENANT_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


async def _call_schedule(
    alert_id: uuid.UUID,
    fire_at: datetime,
    mock_sqs_client: MagicMock,
    *,
    env: dict[str, str] | None = None,
    tenant_id: uuid.UUID = _TENANT_ID,
) -> MagicMock:
    """Invoke schedule_sla_timer with boto3.client patched and optional env overrides.

    Returns the mock SQS client so callers can assert on send_message calls.
    """
    from src.agent.timers import schedule_sla_timer

    patch_target = "boto3.client"
    env_patch = {} if env is None else env

    with patch(patch_target, return_value=mock_sqs_client) as _boto_client_mock:
        if env is not None:
            with patch.dict("os.environ", env_patch, clear=False):
                await schedule_sla_timer(alert_id, fire_at, tenant_id=tenant_id)
        else:
            await schedule_sla_timer(alert_id, fire_at, tenant_id=tenant_id)

    return mock_sqs_client


# ---------------------------------------------------------------------------
# Test 1 — send_message is called exactly once with QueueUrl and MessageBody
# ---------------------------------------------------------------------------


async def test_schedule_sla_timer_sends_message(
    alert_id: uuid.UUID,
    fire_at: datetime,
    mock_sqs_client: MagicMock,
) -> None:
    """boto3 SQS client's send_message must be called once with QueueUrl and MessageBody."""
    client = await _call_schedule(alert_id, fire_at, mock_sqs_client)

    client.send_message.assert_called_once()
    call_kwargs = client.send_message.call_args.kwargs
    assert "QueueUrl" in call_kwargs, "send_message must receive QueueUrl keyword argument"
    assert "MessageBody" in call_kwargs, "send_message must receive MessageBody keyword argument"


# ---------------------------------------------------------------------------
# Test 2 — MessageBody is parseable JSON
# ---------------------------------------------------------------------------


async def test_schedule_sla_timer_message_body_is_valid_json(
    alert_id: uuid.UUID,
    fire_at: datetime,
    mock_sqs_client: MagicMock,
) -> None:
    """The MessageBody value must be a JSON-decodable string."""
    client = await _call_schedule(alert_id, fire_at, mock_sqs_client)

    raw_body = client.send_message.call_args.kwargs["MessageBody"]
    # Must not raise.
    parsed = json.loads(raw_body)
    assert isinstance(parsed, dict), "MessageBody must decode to a JSON object (dict)"


# ---------------------------------------------------------------------------
# Test 3 — JSON body contains alert_id as string form of the UUID
# ---------------------------------------------------------------------------


async def test_schedule_sla_timer_body_contains_alert_id(
    alert_id: uuid.UUID,
    fire_at: datetime,
    mock_sqs_client: MagicMock,
) -> None:
    """Parsed MessageBody must have 'alert_id' equal to str(alert_id)."""
    client = await _call_schedule(alert_id, fire_at, mock_sqs_client)

    body = json.loads(client.send_message.call_args.kwargs["MessageBody"])
    assert "alert_id" in body, "MessageBody JSON must contain 'alert_id' key"
    assert body["alert_id"] == str(alert_id), (
        f"Expected alert_id '{alert_id}' but got '{body['alert_id']}'"
    )


# ---------------------------------------------------------------------------
# Test 4 — JSON body contains fire_at as ISO-format datetime string
# ---------------------------------------------------------------------------


async def test_schedule_sla_timer_body_contains_fire_at(
    alert_id: uuid.UUID,
    fire_at: datetime,
    mock_sqs_client: MagicMock,
) -> None:
    """Parsed MessageBody must have 'fire_at' equal to fire_at.isoformat()."""
    client = await _call_schedule(alert_id, fire_at, mock_sqs_client)

    body = json.loads(client.send_message.call_args.kwargs["MessageBody"])
    assert "fire_at" in body, "MessageBody JSON must contain 'fire_at' key"
    # Must be parseable as a datetime and round-trip cleanly.
    fire_at_str = body["fire_at"]
    assert isinstance(fire_at_str, str), "'fire_at' must be a string"
    recovered = datetime.fromisoformat(fire_at_str)
    assert recovered == fire_at, (
        f"fire_at round-trip failed: sent {fire_at.isoformat()!r}, got {fire_at_str!r}"
    )


# ---------------------------------------------------------------------------
# Test 4b — JSON body contains tenant_id as string form of the UUID
# ---------------------------------------------------------------------------


async def test_schedule_sla_timer_body_contains_tenant_id(
    alert_id: uuid.UUID,
    fire_at: datetime,
    mock_sqs_client: MagicMock,
) -> None:
    """Parsed MessageBody must have 'tenant_id' equal to str(_TENANT_ID)."""
    client = await _call_schedule(alert_id, fire_at, mock_sqs_client)

    body = json.loads(client.send_message.call_args.kwargs["MessageBody"])
    assert "tenant_id" in body, "MessageBody JSON must contain 'tenant_id' key"
    assert body["tenant_id"] == str(_TENANT_ID), (
        f"Expected tenant_id '{_TENANT_ID}' but got '{body['tenant_id']}'"
    )


# ---------------------------------------------------------------------------
# Test 5 — QueueUrl is read from SLA_TIMER_QUEUE_URL env var
# ---------------------------------------------------------------------------


async def test_schedule_sla_timer_uses_queue_url_from_env(
    alert_id: uuid.UUID,
    fire_at: datetime,
    mock_sqs_client: MagicMock,
) -> None:
    """When SLA_TIMER_QUEUE_URL is set, that exact URL must appear in QueueUrl."""
    custom_url = "https://sqs.us-east-1.amazonaws.com/123456789012/prod-sla-timer"
    client = await _call_schedule(
        alert_id,
        fire_at,
        mock_sqs_client,
        env={"SLA_TIMER_QUEUE_URL": custom_url},
    )

    queue_url = client.send_message.call_args.kwargs["QueueUrl"]
    assert queue_url == custom_url, (
        f"Expected QueueUrl={custom_url!r} from env var, got {queue_url!r}"
    )


# ---------------------------------------------------------------------------
# Test 6 — schedule_sla_timer is an async function (coroutinefunction)
# ---------------------------------------------------------------------------


def test_schedule_sla_timer_is_async() -> None:
    """inspect.iscoroutinefunction must return True for schedule_sla_timer."""
    from src.agent.timers import schedule_sla_timer

    assert inspect.iscoroutinefunction(schedule_sla_timer), (
        "schedule_sla_timer must be defined with 'async def'"
    )


# ---------------------------------------------------------------------------
# Test 7 — default QueueUrl contains 'sla-timer' and points to localstack
# ---------------------------------------------------------------------------


async def test_schedule_sla_timer_default_queue_url_is_localstack(
    alert_id: uuid.UUID,
    fire_at: datetime,
    mock_sqs_client: MagicMock,
) -> None:
    """When SLA_TIMER_QUEUE_URL is absent, the default URL must contain 'sla-timer'
    and reference localstack (localhost:4566)."""
    import os

    # Remove the env var entirely so the default kicks in.
    clean_env = {k: v for k, v in os.environ.items() if k != "SLA_TIMER_QUEUE_URL"}

    with patch("boto3.client", return_value=mock_sqs_client):
        with patch.dict("os.environ", clean_env, clear=True):
            from importlib import reload

            import src.agent.timers as timers_module  # noqa: PLC0415

            reload(timers_module)
            await timers_module.schedule_sla_timer(alert_id, fire_at, tenant_id=_TENANT_ID)

    queue_url = mock_sqs_client.send_message.call_args.kwargs["QueueUrl"]
    assert "sla-timer" in queue_url, (
        f"Default QueueUrl must contain 'sla-timer', got {queue_url!r}"
    )
    assert "localhost:4566" in queue_url or "localstack" in queue_url.lower(), (
        f"Default QueueUrl must reference localstack, got {queue_url!r}"
    )
