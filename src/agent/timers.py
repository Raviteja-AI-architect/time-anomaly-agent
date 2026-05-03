"""SLA timer helper for the time-anomaly agent.

Enqueues a deferred SLA fire event onto the SQS queue so the worker
can wake the paused graph at the right moment.

Spec reference: CLAUDE.md — src/worker/ SQS SLA timer worker.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
from datetime import datetime
from uuid import UUID

import boto3


_DEFAULT_QUEUE_URL = "http://localhost:4566/000000000000/sla-timer"


async def schedule_sla_timer(
    alert_id: UUID,
    fire_at: datetime,
    *,
    tenant_id: UUID,
) -> None:
    """Enqueue a deferred SLA event for *alert_id* that fires at *fire_at*.

    The queue URL is read from the ``SLA_TIMER_QUEUE_URL`` environment variable
    at call time so that tests can override it without reloading the module.
    Falls back to the localstack default when the variable is absent.

    boto3 ``send_message`` is synchronous; the call is offloaded to the default
    thread-pool executor so the event loop is never blocked.

    Args:
        alert_id:  Primary key of the ``agent_alerts`` row.
        fire_at:   UTC datetime at which the SLA should fire.
        tenant_id: Owning tenant UUID.  Included in the message so the worker
                   can open a correctly-scoped RLS session without a cross-tenant
                   admin lookup.
    """
    queue_url: str = os.getenv("SLA_TIMER_QUEUE_URL", _DEFAULT_QUEUE_URL)
    message_body: str = json.dumps(
        {
            "alert_id": str(alert_id),
            "tenant_id": str(tenant_id),
            "fire_at": fire_at.isoformat(),
        }
    )

    client = boto3.client("sqs")

    loop = asyncio.get_running_loop()
    await loop.run_in_executor(
        None,
        functools.partial(
            client.send_message,
            QueueUrl=queue_url,
            MessageBody=message_body,
            DelaySeconds=0,
        ),
    )
