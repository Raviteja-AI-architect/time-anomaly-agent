"""SLA timer worker — polls SQS and resumes timed-out LangGraph threads.

Designed as a long-lived async process.  Handles SIGTERM for graceful shutdown.
Idempotent: in-process set deduplicates message IDs so redeliveries are safe
within a single process lifetime.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import signal
from typing import Any
from uuid import UUID

import boto3

from src.config.settings import settings

logger = logging.getLogger(__name__)

_POLL_WAIT_SECONDS = 20
_MAX_MESSAGES = 10


class SlaTimerWorker:
    """Polls the SLA timer SQS queue and resumes paused LangGraph threads."""

    def __init__(
        self,
        queue_url: str | None = None,
        sqs_client: Any | None = None,
    ) -> None:
        self._queue_url = queue_url or settings.SLA_TIMER_QUEUE_URL
        self._sqs = sqs_client or boto3.client(
            "sqs",
            endpoint_url=settings.AWS_ENDPOINT_URL or None,
        )
        self._shutdown = asyncio.Event()
        self._processed: set[str] = set()

    def request_shutdown(self) -> None:
        """Signal the run loop to exit after the current batch."""
        self._shutdown.set()

    async def run(self) -> None:
        """Poll SQS until shutdown is requested."""
        loop = asyncio.get_running_loop()
        try:
            loop.add_signal_handler(signal.SIGTERM, self.request_shutdown)
        except (NotImplementedError, RuntimeError):
            pass  # Windows or non-main-thread environments

        while not self._shutdown.is_set():
            messages = await self._receive_messages()
            for msg in messages:
                await self._handle_message(msg)

    async def _receive_messages(self) -> list[dict]:
        loop = asyncio.get_running_loop()
        try:
            resp = await loop.run_in_executor(
                None,
                functools.partial(
                    self._sqs.receive_message,
                    QueueUrl=self._queue_url,
                    MaxNumberOfMessages=_MAX_MESSAGES,
                    WaitTimeSeconds=_POLL_WAIT_SECONDS,
                    AttributeNames=["All"],
                    MessageAttributeNames=["All"],
                ),
            )
        except Exception:
            logger.exception("SQS receive_message failed; backing off 5 s")
            await asyncio.sleep(5)
            return []
        return resp.get("Messages", [])

    async def _handle_message(self, message: dict) -> None:
        message_id = message["MessageId"]

        if message_id in self._processed:
            logger.debug("Skipping already-processed message %s", message_id)
            await self._delete_message(message)
            return

        try:
            body = json.loads(message["Body"])
            alert_id = UUID(body["alert_id"])
            tenant_id = UUID(body["tenant_id"])
            await self._resume_graph_with_timeout(alert_id, tenant_id=tenant_id)
            self._processed.add(message_id)
        except Exception:
            logger.exception("Failed to process SLA timer message %s", message_id)
        finally:
            await self._delete_message(message)

    async def _resume_graph_with_timeout(
        self, alert_id: UUID, *, tenant_id: UUID
    ) -> None:
        """Look up the alert's LangGraph thread and resume it with a timeout signal.

        Uses get_tenant_session(tenant_id) for the DB lookup so RLS is enforced;
        tenant_id is sourced from the SQS message payload, not from a cross-tenant
        admin query.
        """
        from sqlalchemy import text as sa_text

        from src.agent.graph import build_graph
        from src.db.session import get_tenant_session

        async with get_tenant_session(tenant_id) as session:
            row = (
                await session.execute(
                    sa_text(
                        "SELECT langgraph_thread_id FROM agent_alerts WHERE id = :id"
                    ),
                    {"id": str(alert_id)},
                )
            ).fetchone()

        if row is None or not row.langgraph_thread_id:
            logger.warning("SLA timer: no active thread for alert %s — skipping", alert_id)
            return

        thread_id: str = row.langgraph_thread_id
        graph = build_graph(interrupt_before=["parse_reply"])
        config = {"configurable": {"thread_id": thread_id}}
        await graph.ainvoke({"inbound_sms_body": "TIMEOUT"}, config=config)
        logger.info("SLA timeout fired for alert %s thread %s", alert_id, thread_id)

    async def _delete_message(self, message: dict) -> None:
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(
                None,
                functools.partial(
                    self._sqs.delete_message,
                    QueueUrl=self._queue_url,
                    ReceiptHandle=message["ReceiptHandle"],
                ),
            )
        except Exception:
            logger.exception(
                "Failed to delete SQS message %s", message.get("MessageId")
            )


async def main() -> None:
    worker = SlaTimerWorker()
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
