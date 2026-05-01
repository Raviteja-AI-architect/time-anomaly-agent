"""run_detectors — LangGraph node that sweeps all detectors for a placement.

Spec reference:
  CLAUDE.md hard rules #5 (audit event), #6 (idempotency), #2 (TDD).

Responsibilities (single node, single responsibility):
  1. Open a tenant-scoped DB session.
  2. Build a DetectContext from incoming state.
  3. Run detect_a1, detect_a2, detect_b (catch NotImplementedError), detect_c.
  4. Persist each AlertCandidate via INSERT … ON CONFLICT DO NOTHING RETURNING id.
  5. Write one audit event row.
  6. Return a dict of state updates; never raise.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import text

from src.agent.audit import write_audit_event
from src.agent.benchmarks import HistoricalAverageProvider
from src.agent.detectors import detect_a1, detect_a2, detect_b, detect_c
from src.agent.detectors.types import DetectContext, TimeAnomalyConfig
from src.agent.state import TimeAnomalyAlertState
from src.db.session import get_tenant_session

logger = logging.getLogger(__name__)

_INSERT_SQL = text(
    """
    INSERT INTO agent_alerts (
        id,
        tenant_id,
        placement_id,
        alert_type,
        severity,
        state,
        pay_period_end,
        pay_period_start,
        trigger_context
    ) VALUES (
        gen_random_uuid(),
        :tid,
        :pid,
        :atype,
        :sev,
        'NEW',
        :period_end,
        :period_start,
        :ctx::json
    )
    ON CONFLICT (tenant_id, placement_id, pay_period_end, alert_type) DO NOTHING
    RETURNING id
    """
)


async def run_detectors(state: TimeAnomalyAlertState) -> dict[str, Any]:
    """Sweep all detectors and persist any new AlertCandidates.

    Always returns a dict; never raises. On unexpected exception the dict
    contains error_message so the graph router can decide how to proceed.
    """
    try:
        tenant_id: UUID = state["tenant_id"]
        placement_id: UUID = state["placement_id"]
        alert_id: UUID = state["alert_id"]

        async with get_tenant_session(tenant_id) as session:
            ctx = DetectContext(
                tenant_id=tenant_id,
                as_of_date=state["period_end_date"],
                config=TimeAnomalyConfig(),
                session=session,
            )

            # --- Collect candidates from all detectors -------------------------
            candidates = []
            candidates += await detect_a1(ctx, placement_id)
            candidates += await detect_a2(ctx, placement_id)

            try:
                await detect_b(ctx, placement_id)
            except NotImplementedError:
                logger.info("detect_b not yet implemented — skipping")

            benchmark = HistoricalAverageProvider(session=session)
            candidates += await detect_c(ctx, placement_id, benchmark)

            # --- Persist each candidate (idempotent) ---------------------------
            new_ids: list[UUID] = []
            for candidate in candidates:
                result = await session.execute(
                    _INSERT_SQL,
                    {
                        "tid": str(candidate.tenant_id),
                        "pid": str(candidate.placement_id),
                        "atype": candidate.alert_type,
                        "sev": candidate.severity,
                        "period_end": candidate.period_end_date,
                        "period_start": candidate.period_start_date,
                        "ctx": json.dumps(candidate.trigger_context),
                    },
                )
                new_id = result.scalar_one()
                if new_id is not None:
                    new_ids.append(new_id)

            # --- Audit event (hard rule #5) ------------------------------------
            await write_audit_event(
                session,
                tenant_id,
                alert_id,
                "node.run_detectors",
                metadata={"candidates_found": len(candidates), "new_alerts": len(new_ids)},
            )

            return {
                "detected_alert_ids": [str(uid) for uid in new_ids],
                "current_node": "run_detectors",
                "error_message": None,
            }

    except Exception as exc:  # noqa: BLE001
        logger.exception("run_detectors failed: %s", exc)
        return {
            "error_message": str(exc),
            "current_node": "run_detectors",
        }
