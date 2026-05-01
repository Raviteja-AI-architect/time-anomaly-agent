# Time Anomaly Agent — Project Context

## What this is
Standalone AI agent that detects timesheet anomalies in Bullhorn ATS data and resolves them via SMS conversations with employees, escalating to humans (HITL) for any action that touches BTE (Bullhorn Time & Expense).

## Operating model
Detect → Agent Action → Wait/Recheck → Escalate to HITL → Close.
Three alert groups, four detectors:
- **Group A** — Missing Time. Two detectors: **A1** (first miss) and **A2** (consecutive miss, N+ periods)
- **Group B** — Unapproved Time. **TBD** — BRD section truncated. Detector stubbed.
- **Group C** — Hours Over Limit & Variance. One detector covering REG / OT / Total / Variance.

## Stack
- Python 3.11, FastAPI, LangGraph, SQLAlchemy 2.x async, Alembic
- PostgreSQL 16 with Row-Level Security (RLS) per tenant
- Twilio for SMS (in + out), Bullhorn ATS REST API for write-backs to BH1
- Resend for recruiter email
- Pytest, Docker Compose for local dev

## Action authority split (CRITICAL)
- **Agent does directly via BH1 ATS REST API:** read placement, update placement end date, update placement status, add placement note, set/release charge hold (BillableCharge entity), send recruiter email
- **HITL only (no automation, no scraping):** mark timesheet DNW in BTE, reverse DNW in BTE
  - The agent prepares a deeplink + recommended action, queues it in the dashboard, and waits for a human to click "I marked it DNW" before the flow continues.
- **No browser automation. No Playwright. No RPA. Period.**

## Hard rules
1. **Multi-tenant from day 1.** Every business-data table has `tenant_id UUID NOT NULL`. Every query goes through `get_tenant_session(tenant_id)` which runs `SET LOCAL app.tenant_id = '<uuid>'` before any read.
2. **No code without a failing test first.** TDD. Write the test, watch it fail, then write the code.
3. **No mock/fixture data in `src/`.** Test data lives in `tests/fixtures/` only.
4. **Agents never take irreversible actions without an explicit recheck step.** Every Bullhorn write is preceded by `confirm_intent` and followed by `verify_write`.
5. **Every graph node writes an `agent_alert_events` row.** Append-only, DB trigger enforced. "Agent action" = a graph node transition. Detectors are pure functions and do NOT write events themselves; the `run_detectors` node writes the audit event for the sweep.
6. **Idempotency.** Detectors must be safe to re-run on the same (tenant, placement, period) without duplicating alerts.
7. **No secrets in code or git.** All credentials via env vars. `BULLHORN_CREDS_KEK` encrypts per-tenant Bullhorn creds at rest.
8. **BTE actions are always HITL.** No exceptions, ever. The agent never logs into BTE.

## Folder map
- `src/agent/` — LangGraph state machine, detectors, nodes
- `src/api/` — FastAPI routers (alerts, HITL, SMS webhook)
- `src/db/` — SQLAlchemy models, session factories, RLS helpers. Note: per-tenant Bullhorn OAuth tokens live in their own `bullhorn_credentials` table (one row per tenant, encrypted access + refresh tokens, KEK-versioned via Fernet MultiFernet, plus per-tenant `rest_url` cluster URL).
- `src/sms/` — Twilio client + inbound webhook reply parser + conversation state
- `src/bullhorn/` — BH1 ATS REST API client (auth + ats.py only — no BTE)
- `src/worker/` — SQS SLA timer worker (local: localstack)
- `src/config/` — Pydantic settings
- `migrations/versions/` — Alembic migrations (numbered, no skip)
- `tests/unit/` — pure logic tests, no DB
- `tests/integration/` — DB + LangGraph tests
- `tests/fixtures/` — sample timesheets, alerts, BH responses

## Sub-agents available (delegate proactively)
- `schema-architect` — designing tables, RLS policies, migrations
- `detector-builder` — writing alert detectors with tests
- `gateway-builder` — Bullhorn BH1 ATS REST adapter functions
- `nodes-builder` — LangGraph nodes
- `test-writer` — writing tests before implementation
- `code-reviewer` — reviewing diffs before commit

## Definition of Done for any task
- [ ] Failing test written first
- [ ] Implementation makes test pass
- [ ] `pytest -x` green for affected suite
- [ ] No `print()`, no commented-out code, no TODOs without a reference (ticket ID, BRD section, or spec doc — pure `# TODO` with no context is rejected)
- [ ] Type hints on every public function
- [ ] If touching DB: migration written, `alembic upgrade head` clean, `alembic downgrade -1 && upgrade head` reversible
- [ ] If multi-tenant table: RLS policy in same migration, RLS isolation test in `tests/integration/test_rls.py`

## Phase 4 known issues (resolve as part of Phase 4)

These were flagged at end-of-Phase-3c and are **not** to be lost when Phase 4 starts.

1. **`close_alert` resolution-state mapping is missing.** `src/agent/nodes/close_alert.py` reads `state["alert_state"]` verbatim. The BH-write sub-chain (`confirm_intent → BH-write → verify_write → close_alert`) reaches it with `state["alert_state"] == "AGENT_PROCESSING"` — wrong. Fix: add a `set_resolution_state` node between `verify_write` and `close_alert` that maps the path taken to one of `{EMPLOYEE_CORRECTED, AGENT_AUTO_RESOLVED, MANUALLY_RESOLVED, PERMANENT_EXCEPTION, CYCLE_EXCEPTION}`. Inline TODO is at `src/agent/nodes/close_alert.py`. Phase 4 prompt `docs/prompts.md` §4 step 8 describes the implementation.

2. **REG / OT hours split source is unknown.** `Bullhorn.Timesheet.hoursWorked` is a single total. The REG vs OT breakdown likely lives on `TimesheetVersion` or `TimesheetEntry` (child rows). Resolve by running `GET /meta/TimesheetVersion` and `GET /meta/TimesheetEntry` once during Phase 4. See `docs/bullhorn-api/README.md` §6 item 5 (the "Things NOT Documented Here" list). Until resolved, detectors `C_REG` and `C_OT` cannot fire on real data — they only work against the local `timesheets` cache where the columns exist.

3. **Other Phase 4 metadata fetches that need to happen once:** exact `PlacementStatus` enum strings (`GET /meta/Placement`), `BillableCharge` field shape (`GET /meta/BillableCharge`, since it's not in the public REST docs), Note→Placement association mechanism (single PUT vs separate association call). Findings should land in `docs/bullhorn-api/README.md`.

## Phase 5 prerequisites (do this first when Phase 5 starts)

The `sms_conversations` table was specced in Phase 1 but **deferred and never built**. It is required by `src/sms/conversation.py`. The first migration of Phase 5 must create it (model in `src/db/models.py`, migration in `migrations/versions/`, RLS isolation test in `tests/integration/test_rls.py`). Schema is defined in `docs/prompts.md` Phase 5 §0.

## Out of scope (do not build)
- BTE automation of any kind (Playwright, Selenium, RPA, AJAX replay)
- nBrain integration
- VMS reconciliation, invoice matching, collections, compliance agents
- Marketing site, brand assets
- AI Advisory Board
