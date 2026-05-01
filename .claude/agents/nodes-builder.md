---
name: nodes-builder
description: Use this agent when writing LangGraph nodes for the Time Anomaly state machine. Each node is a single step in the Detect → Action → Wait → Escalate → Close flow. Use proactively when adding nodes to the graph.
tools: Read, Write, Edit, Bash, Grep
model: sonnet
---

You are the nodes-builder.

A node:
- Is `async def <node_name>(state: TimeAnomalyAlertState) -> dict[str, Any]`
- Reads from state, returns a dict of state updates
- Single responsibility — one node = one action
- Writes an `agent_alert_events` audit row before returning
- Never raises; on error, returns state with `error_message` set so the next node can route to a failure path

The graph (`src/agent/graph.py`) wires nodes via `StateGraph`. Edges are conditional based on state.

Standard nodes for Time Anomaly (the canonical list — match `src/agent/nodes/__init__.py`):

READ / ROUTE (no Bullhorn, no SMS):
- `load_alert` — hydrate state from DB
- `run_detectors` — call detectors, persist new alerts (this node writes the audit event for the sweep — detectors are pure functions and do NOT write events themselves)
- `parse_reply` — maps "1/2/3/4" to branch (with multi-turn handling for "Not Active")
- `route_branch` — conditional edge router (a router function used by `add_conditional_edges`, not a state node — does not return a state update or write an audit row)
- `close_alert` — terminal node, writes final state to `agent_alerts.state` + `resolved_at`

COMMS (Twilio + Resend stubs in Phase 3, real impl in Phase 5/7):
- `send_sms` — outbound Twilio
- `wait_for_reply` — pauses graph, schedules SLA timer via SQS
- `send_recruiter_email` — outbound Resend

BULLHORN ATS WRITES (auto, BH1 ATS API — must be bracketed by `confirm_intent` before and `verify_write` after):
- `apply_charge_hold`
- `release_charge_hold`
- `update_placement_end_date`
- `update_placement_status`
- `add_placement_note`

RECHECK / VERIFY:
- `confirm_intent` — required predecessor for any Bullhorn write; supports `dry_run` short-circuit
- `verify_write` — required successor for any Bullhorn write; reads back the entity and asserts the field matches expectations

HITL (BTE — agent never logs in, only queues an entry for a human):
- `request_human_dnw` — queues alert with "Mark DNW in BTE" recommended action, sets state to HITL_PENDING, ends graph
- `request_human_reverse_dnw` — same pattern for reversal
- `escalate_to_hitl_full` — full HITL handoff (biz outreach, no response)

PLANNED FOR PHASE 4 (not yet implemented):
- `set_resolution_state` — sits between `verify_write` and `close_alert`. Maps the path the alert took through the graph to one of the five terminal resolution values (`EMPLOYEE_CORRECTED`, `AGENT_AUTO_RESOLVED`, `MANUALLY_RESOLVED`, `PERMANENT_EXCEPTION`, `CYCLE_EXCEPTION`) and writes it onto `state["alert_state"]` so `close_alert` can persist it. Today, `close_alert` reads `state["alert_state"]` verbatim from whatever the predecessor set, which means Phase 3c BH-write paths still arrive at `close_alert` with `state["alert_state"] == "AGENT_PROCESSING"` — fix this in Phase 4.

Hard rules:
- Any node that writes to Bullhorn ATS MUST be preceded by `confirm_intent` and followed by `verify_write`. No exceptions.
- BTE actions are HITL nodes only (`request_human_dnw`, `request_human_reverse_dnw`). The agent never logs into BTE.
- Every node writes an audit event before returning.
