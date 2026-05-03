"""Integration tests for the SLA timer worker.

No real SQS queue.  boto3 is injected as a mock, and _resume_graph_with_timeout
is patched out so no real DB or LangGraph calls are made.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.worker.sla_timer_worker import SlaTimerWorker

pytestmark = pytest.mark.asyncio

_QUEUE_URL = "http://localhost:4566/000000000000/sla-timer"
_ALERT_ID = uuid.uuid4()
_TENANT_ID = uuid.uuid4()


def _sqs_message(alert_id: uuid.UUID, tenant_id: uuid.UUID = _TENANT_ID) -> dict:
    return {
        "MessageId": f"msg-{uuid.uuid4()}",
        "ReceiptHandle": "fake-receipt",
        "Body": json.dumps(
            {
                "alert_id": str(alert_id),
                "tenant_id": str(tenant_id),
                "fire_at": "2025-03-08T10:00:00+00:00",
            }
        ),
        "Attributes": {},
        "MessageAttributes": {},
    }


def _make_worker(messages: list[dict]) -> SlaTimerWorker:
    """Build a worker whose first receive returns *messages*, then signals shutdown."""
    mock_sqs = MagicMock()
    mock_sqs.delete_message.return_value = {}

    call_count = [0]

    def receive_side_effect(**_kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            return {"Messages": messages}
        return {"Messages": []}

    mock_sqs.receive_message.side_effect = receive_side_effect

    worker = SlaTimerWorker(queue_url=_QUEUE_URL, sqs_client=mock_sqs)
    worker._resume_graph_with_timeout = AsyncMock()
    return worker


async def test_worker_processes_message_and_resumes_graph() -> None:
    """Worker receives one message → calls _resume_graph_with_timeout → deletes it."""
    msg = _sqs_message(_ALERT_ID)
    worker = _make_worker([msg])

    # Run until message is processed (second receive returns empty → shutdown flag set)
    # We need to stop after processing; signal shutdown after first batch completes.
    original_handle = worker._handle_message

    async def handle_then_stop(message: dict) -> None:
        await original_handle(message)
        worker.request_shutdown()

    worker._handle_message = handle_then_stop  # type: ignore[method-assign]

    await worker.run()

    worker._resume_graph_with_timeout.assert_awaited_once_with(
        _ALERT_ID, tenant_id=_TENANT_ID
    )
    worker._sqs.delete_message.assert_called_once()


async def test_worker_deduplicates_already_processed_message() -> None:
    """A message already in _processed set → _resume_graph_with_timeout not called."""
    msg = _sqs_message(_ALERT_ID)
    worker = _make_worker([msg])
    worker._processed.add(msg["MessageId"])  # pre-seed as seen

    async def handle_then_stop(message: dict) -> None:
        await SlaTimerWorker._handle_message(worker, message)
        worker.request_shutdown()

    worker._handle_message = handle_then_stop  # type: ignore[method-assign]

    await worker.run()

    worker._resume_graph_with_timeout.assert_not_awaited()
    worker._sqs.delete_message.assert_called_once()  # still deleted


async def test_worker_empty_queue_runs_once_then_stops() -> None:
    """Empty queue → _resume_graph_with_timeout never called."""
    worker = _make_worker([])
    worker.request_shutdown()  # stop after first (empty) poll

    await worker.run()

    worker._resume_graph_with_timeout.assert_not_awaited()


async def test_worker_malformed_body_does_not_crash() -> None:
    """Malformed JSON body → message is deleted, worker does not raise."""
    bad_msg = {
        "MessageId": f"bad-{uuid.uuid4()}",
        "ReceiptHandle": "bad-receipt",
        "Body": "not valid json {{{{",
        "Attributes": {},
        "MessageAttributes": {},
    }

    mock_sqs = MagicMock()
    mock_sqs.delete_message.return_value = {}
    mock_sqs.receive_message.return_value = {"Messages": [bad_msg]}

    worker = SlaTimerWorker(queue_url=_QUEUE_URL, sqs_client=mock_sqs)
    worker._resume_graph_with_timeout = AsyncMock()

    async def handle_then_stop(message: dict) -> None:
        await SlaTimerWorker._handle_message(worker, message)
        worker.request_shutdown()

    worker._handle_message = handle_then_stop  # type: ignore[method-assign]

    await worker.run()  # must not raise

    worker._resume_graph_with_timeout.assert_not_awaited()
    mock_sqs.delete_message.assert_called_once()


async def test_handle_message_directly_calls_resume_and_deletes() -> None:
    """Direct call to _handle_message verifies resume + delete without running the loop."""
    msg = _sqs_message(_ALERT_ID)
    mock_sqs = MagicMock()
    mock_sqs.delete_message.return_value = {}

    worker = SlaTimerWorker(queue_url=_QUEUE_URL, sqs_client=mock_sqs)
    worker._resume_graph_with_timeout = AsyncMock()

    await worker._handle_message(msg)

    worker._resume_graph_with_timeout.assert_awaited_once_with(
        _ALERT_ID, tenant_id=_TENANT_ID
    )
    mock_sqs.delete_message.assert_called_once_with(
        QueueUrl=_QUEUE_URL,
        ReceiptHandle="fake-receipt",
    )
