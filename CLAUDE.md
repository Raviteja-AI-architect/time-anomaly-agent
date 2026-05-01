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
- `src/db/` — SQLAlchemy models, session factories, RLS helpers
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

## Out of scope (do not build)
- BTE automation of any kind (Playwright, Selenium, RPA, AJAX replay)
- nBrain integration
- VMS reconciliation, invoice matching, collections, compliance agents
- Marketing site, brand assets
- AI Advisory Board
