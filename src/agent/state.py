"""TimeAnomalyAlertState — the single TypedDict that flows through every graph node.

All fields are optional (total=False) except the handful set at graph entry by
load_alert. Nodes read what they need and return a dict of only the fields they
change; LangGraph merges updates into the running state.
"""

from __future__ import annotations

from datetime import date
from typing import Any, TypedDict
from uuid import UUID


class TimeAnomalyAlertState(TypedDict, total=False):
    # ------------------------------------------------------------------ core
    # Set by load_alert at graph entry; every subsequent node can read these.
    alert_id: UUID
    tenant_id: UUID
    placement_id: UUID
    period_end_date: date
    alert_type: str          # 'A1' | 'A2' | 'B' | 'C_REG' | 'C_OT' | 'C_TOTAL' | 'C_VARIANCE'
    severity: str            # 'MEDIUM' | 'HIGH'
    alert_state: str         # mirrors agent_alerts.state column

    # ------------------------------------------------------------ error / meta
    error_message: str | None
    retry_count: int
    current_node: str | None      # last node that ran — written by each node for debug
    langgraph_thread_id: str | None

    # --------------------------------------------------------------- detector
    # run_detectors writes this after persisting new AlertCandidate rows.
    detected_alert_ids: list[str]   # UUID strings of newly created agent_alerts rows

    # ------------------------------------------------------------------- SMS
    phone_number: str | None            # E.164 employee phone; populated before send_sms
    sms_conversation_id: str | None
    outbound_sms_body: str | None
    inbound_sms_body: str | None
    employee_reply_choice: str | None   # '1' | '2' | '3' | '4'
    sms_outreach_sent_at: str | None    # ISO datetime string

    # ---------------------------------------------------------------- SLA timer
    sla_fire_at: str | None    # ISO datetime string — when the SQS timer will fire

    # ---------------------------------------------------------- Bullhorn writes
    # confirm_intent sets this True; any BH write node checks it first.
    confirm_intent_confirmed: bool
    bullhorn_write_result: dict[str, Any] | None   # raw response from BH1 for verify_write

    # Fields gathered before BH write nodes execute.
    new_placement_end_date: date | None
    new_placement_status: str | None
    charge_hold_id: str | None          # BillableCharge entity ID for hold ops
    placement_note_text: str | None

    # ------------------------------------------------------ recruiter email
    recruiter_email_address: str | None
    recruiter_email_subject: str | None
    recruiter_email_body: str | None
    recruiter_email_template_key: str | None  # overrides default key derived from alert_type

    # ------------------------------------------------------------------ HITL
    # Set by request_human_* and escalate_to_hitl_full nodes.
    hitl_request_id: UUID | None
    hitl_recommended_action: str | None    # human-readable action description
    hitl_deeplink_url: str | None          # BTE deep-link for the human to click
    hitl_queued_at: str | None             # ISO datetime string

    # ---------------------------------------------------------- BH write routing
    # Caller sets this before routing to confirm_intent so the graph knows which
    # BH write node to fan out to after the gate passes.
    pending_bh_action: str | None  # 'apply_charge_hold' | 'release_charge_hold' | 'update_placement_end_date' | 'update_placement_status' | 'add_placement_note'
