# time-anomaly-agent

**Phase 8 complete** — E2E tests + smoke tests + demo script

Standalone AI agent that detects timesheet anomalies in Bullhorn ATS data and resolves them via
SMS conversations with employees, escalating to a human dashboard for any action that touches
BTE (Bullhorn Time & Expense).

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  Cron / SQS SLA timer                                           │
│       │                                                         │
│       ▼                                                         │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │  LangGraph State Machine                                  │  │
│  │                                                           │  │
│  │  run_detectors ──► send_sms ──► wait_for_reply           │  │
│  │       │                               │                   │  │
│  │       │ (pre-seeded alert)            ▼                   │  │
│  │       │                         parse_reply               │  │
│  │       │                               │                   │  │
│  │       │           ┌───────────────────┼────────────────┐  │  │
│  │       │           ▼                   ▼                ▼  │  │
│  │       │    reply "1"/"2"        reply "3"         reply "4"│  │
│  │       │           │                   │                │  │  │
│  │       │    send_recruiter_email  request_human_dnw  escalate│  │
│  │       │           │                   │                   │  │
│  │       │    set_resolution_state  HITL_PENDING             │  │
│  │       │           │                                       │  │
│  │       └──────► close_alert ◄──────────────────────────────┘  │
│  └──────────────────────────────────────────────────────────┘  │
│                                                                 │
│  FastAPI ─► /sms/inbound (Twilio webhook)                      │
│           ─► /api/v1/alerts  (HITL dashboard)                  │
│           ─► /api/v1/auth/login                                 │
│                                                                 │
│  PostgreSQL 16 (RLS per tenant) + Resend email + Twilio SMS    │
└─────────────────────────────────────────────────────────────────┘
```

---

## Quick start

```bash
# 1. Clone + env
git clone <repo>
cd time-anomaly-agent
cp .env.example .env          # fill in required vars

# 2. Start services
docker compose up -d          # postgres + localstack

# 3. Apply migrations
alembic upgrade head

# 4. Run all tests
pytest -x                     # unit + integration + e2e

# 5. Start API
uvicorn src.api.app:app --reload --port 8000

# 6. Demo walkthrough
cat docs/demo-script.md
```

---

## Project structure

```
src/
  agent/          LangGraph state machine, detectors, nodes
  api/            FastAPI routers (alerts, HITL, SMS webhook)
  bullhorn/       BH1 ATS REST API client (auth + ats.py)
  db/             SQLAlchemy models, session factories, RLS helpers
  sms/            Twilio client, inbound parser, conversation state
  worker/         SQS SLA timer worker
  config/         Pydantic settings

tests/
  unit/           Pure logic tests, no DB
  integration/    DB + LangGraph integration tests
  e2e/            Full-graph end-to-end tests (real DB, mocked external)
  fixtures/       Sample timesheets, alerts, BH responses

scripts/
  smoke_test_bullhorn_sandbox.py   BH1 read/write canary

docs/
  demo-script.md   20-minute walkthrough of all three resolution branches
  prompts.md       Build prompts used for each phase
  bullhorn-api/    Reverse-engineered BH API notes
```

---

## Detection groups

| Group | Detector | Trigger |
|-------|----------|---------|
| A1 | First miss | Placement active, no timesheet for current period |
| A2 | Consecutive miss | N+ consecutive periods missing (N configurable) |
| B  | Unapproved time | *Stubbed — BRD section truncated* |
| C  | Hours over limit / variance | REG / OT / total outside placement thresholds |

---

## Employee reply routing

| Reply | Meaning | Agent action | Resolution |
|-------|---------|-------------|-----------|
| 1 | Will submit shortly | Send recruiter email | `EMPLOYEE_CORRECTED` |
| 2 | Already submitted | Close silently | `EMPLOYEE_CORRECTED` |
| 3 | No longer on assignment | Queue HITL (mark DNW in BTE) | `MANUALLY_RESOLVED` |
| 4 | Need help | Full escalation to recruiter | `HITL_PENDING` |

---

## Action authority

| Action | Who does it |
|--------|------------|
| Read placement | Agent (BH1 REST API) |
| Update placement end date | Agent (BH1 REST API) |
| Update placement status | Agent (BH1 REST API) |
| Add placement note | Agent (BH1 REST API) |
| Set / release charge hold | Agent (BH1 REST API) |
| Send recruiter email | Agent (Resend) |
| Mark timesheet DNW in BTE | **Human only** (HITL dashboard deeplink) |
| Reverse DNW in BTE | **Human only** (HITL dashboard deeplink) |

No browser automation. No Playwright. No RPA.

---

## Known limitations

- **Group B detector is stubbed** — fires `SELECT 1` only; BRD section for unapproved-time logic was truncated and is not yet implemented.
- **BH write nodes are stubs** — `update_placement_end_date`, `update_placement_status`, and `add_placement_note` run `SELECT 1` instead of real Bullhorn API calls. The gateway client in `src/bullhorn/` provides the real methods; swapping in requires replacing the stub body in each node.
- **REG/OT split is unresolved** — `Bullhorn.Timesheet.hoursWorked` is a single total. Detectors `C_REG` and `C_OT` cannot fire on real data until the split source (`TimesheetVersion` or `TimesheetEntry`) is confirmed from `GET /meta/TimesheetVersion`.
- **Single-tenant SMS routing** — outbound SMS is sent to the phone number in agent state. Multi-placement routing (one employee, multiple placements) requires a disambiguation step not yet implemented.
- **No MFA on BH service accounts** — the OAuth password-grant flow requires a service account without MFA; this is a Bullhorn account configuration requirement.

---

## Sandbox smoke test

Verifies the BH1 auth + read/write path against a real Bullhorn sandbox without touching production:

```bash
ENVIRONMENT=sandbox \
BULLHORN_SANDBOX_CLIENT_ID=... \
BULLHORN_SANDBOX_CLIENT_SECRET=... \
BULLHORN_SANDBOX_API_USER=... \
BULLHORN_SANDBOX_API_PASSWORD=... \
BULLHORN_SANDBOX_CANARY_PLACEMENT_ID=123456 \
python scripts/smoke_test_bullhorn_sandbox.py
```

The script refuses to run unless `ENVIRONMENT` is `staging` or `sandbox`. Do not add it to CI.

---

## Phase history

| Phase | Description | Tests |
|-------|-------------|-------|
| 0 | Repo scaffold, DB schema, migrations 001–003 | — |
| 1 | RLS, tenant session factory, audit events | 42 |
| 2b | Detectors A1, A2, B (stub), C | 117 |
| 3c | LangGraph state machine, 10 nodes | 247 |
| 4 | Bullhorn ATS gateway (auth + ats.py) | 297 |
| 4d | Metadata exploration scripts | 460 |
| 5 | Twilio SMS + conversation state + SLA worker | 535 |
| 6 | HITL dashboard (FastAPI + React) | 494 |
| 7 | Email channel via Resend | 609 |
| 8 | E2E tests + smoke test + demo script | 609+ |
