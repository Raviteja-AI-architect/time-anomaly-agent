---
name: new-node
description: Scaffold a LangGraph node + failing test, with confirm_intent/verify_write reminder for Bullhorn writes.
---

# /new-node

Creates a LangGraph node + test pair, then drives the TDD cycle. Detects whether the node is a Bullhorn write and includes the confirm_intent/verify_write requirement automatically.

## Usage

```
/new-node <name>
```

Examples:
- `/new-node send_sms`
- `/new-node parse_reply`
- `/new-node apply_charge_hold`            (Bullhorn write — auto-includes confirm/verify)
- `/new-node update_placement_end_date`    (Bullhorn write — auto-includes confirm/verify)
- `/new-node add_placement_note`           (Bullhorn write — auto-includes confirm/verify)
- `/new-node release_charge_hold`          (Bullhorn write — auto-includes confirm/verify)
- `/new-node request_human_dnw`            (HITL — agent does NOT write to BTE)
- `/new-node verify_write`                 (verifier itself)

## Steps

1. Validate `<name>` matches `[a-z][a-z0-9_]*` and isn't already taken in `src/agent/nodes/__init__.py`.
2. Detect node category by name pattern (in this order — HITL first so it wins over the BH-write pattern):
   - HITL: matches `request_human_*` or `escalate_to_hitl_*` → no Bullhorn imports allowed; node only sets state and queues a HITL entry.
   - Bullhorn write: matches `apply_*`, `update_placement_*`, `add_*_note`, `set_*`, `release_*` → auto-include confirm_intent/verify_write reminder; node imports from `src/bullhorn/ats.py`.
   - Read / parse / route / verify / terminal: everything else (`load_*`, `run_*`, `parse_*`, `route_*`, `verify_*`, `close_*`, `send_sms`, `wait_for_*`, `send_recruiter_email`, `confirm_intent`, `set_resolution_state`).
3. Create empty files:
   - `src/agent/nodes/<name>.py`
   - `tests/unit/test_node_<name>.py` (or `tests/integration/...` if DB-backed)
4. Invoke the `test-writer` sub-agent. The tests MUST cover:
   - State load → state-update return value
   - `agent_alert_events` audit row written before return
   - Error path: returns state with `error_message` set, never raises
   - For Bullhorn-write nodes: test that the predecessor in the graph is a `confirm_intent` node and the successor is a `verify_write` node
   - For HITL nodes: test that the agent never invokes Bullhorn API directly — it only sets state and queues a HITL request
5. Run pytest, confirm tests fail.
6. Invoke the `nodes-builder` sub-agent to implement.
7. Run `/review-diff`.

## Acceptance

- Two new files (node + test)
- Tests green
- Node follows `.claude/agents/nodes-builder.md` rules: single responsibility, audit row, no raises
- For Bullhorn-write nodes: `src/agent/graph.py` is updated so `confirm_intent` precedes and `verify_write` follows
- For HITL nodes: no `from src.bullhorn` import in the node file
- code-reviewer returns APPROVED
