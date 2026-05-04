# Time Anomaly Agent — Project Context

## What this is
A multi-tenant SaaS that watches each customer's Bullhorn ATS data, detects timesheet anomalies, talks to the contractor over SMS to resolve what it can, and escalates the rest to a HITL dashboard for the customer's operations team. Sold to staffing agencies; never to contractors directly.

## Operating model
Sync (every 4h, per tenant) → Detect → Agent Action → Wait/Recheck → Escalate to HITL → Close.

Three alert groups:
- **Group A** — Missing Time. Two detectors: **A1** (first miss) and **A2** (consecutive miss, N+ periods).
- **Group B** — Unapproved Time. **Parked for v1.1** — see `docs/group-b-questions.md` for the open spec questions.
- **Group C** — Hours Over Limit & Variance. One detector covering REG / OT / Total / Variance.

## Users (personas)
- **Contractor** — Twilio SMS only; replies to a 4-option menu.
- **Recruiter** (at agency) — gets transactional email; may log in as `viewer` role.
- **HITL Ops / Manager** (at agency) — uses the React dashboard; closes escalations.
- **Tenant Admin** (at agency) — manages dashboard users; today via DB / `bootstrap_tenant.py`, future admin UI.
- **Platform Operator** (us) — onboards tenants, watches CloudWatch + Sentry.

## Stack
- Python 3.11, FastAPI, LangGraph, SQLAlchemy 2.x async, Alembic
- PostgreSQL 16 with Row-Level Security (RLS) per tenant
- Twilio SMS (in + out); 10DLC required for US
- AWS SES for email (replacing Resend — see ADR 002)
- Bullhorn BH1 ATS REST API for read + write
- AWS RDS Postgres + ECS Fargate + ALB + SQS + ElastiCache Redis + Secrets Manager + CloudWatch
- Sentry for errors
- Terraform for infra; GitHub Actions for CI/CD
- Pytest, Docker Compose for local dev

## Action authority split (CRITICAL)
- **Agent does directly via BH1 ATS REST API:** read placement, update placement end date, update placement status, add placement note, set/release charge hold (BillableCharge), send recruiter email (via SES).
- **HITL only (no automation, no scraping):** mark timesheet DNW in BTE, reverse DNW in BTE.
  - Agent prepares a deeplink + recommended action, queues it in the dashboard, waits for a human to click "I marked it DNW" before continuing.
- **No browser automation. No Playwright. No RPA. Period.**

## Hard rules (non-negotiable)
1. **Multi-tenant from day 1.** Every business-data table has `tenant_id UUID NOT NULL`. Every query goes through `get_tenant_session(tenant_id)` which runs `SET LOCAL app.tenant_id = '<uuid>'` before any read.
2. **No code without a failing test first.** TDD. Write the test, watch it fail, then write the code.
3. **No mock/fixture data in `src/`.** Test data lives in `tests/fixtures/` only.
4. **Agents never take irreversible actions without an explicit recheck step.** Every Bullhorn write is preceded by `confirm_intent` and followed by `verify_write`. Each BH write node also internally asserts `state["confirm_intent_confirmed"] == True`.
5. **Every graph node writes an `agent_alert_events` row.** Append-only, DB-trigger enforced. Detectors are pure functions and do NOT write events themselves; the `run_detectors` node writes the audit event for the sweep.
6. **Idempotency.** Detectors safe to re-run on the same `(tenant, placement, period)`; sync safe to re-run; email/SMS sends idempotent via `email_sends` / SMS conversation state.
7. **No secrets in code or git.** All credentials via env vars, served from AWS Secrets Manager in production. `BULLHORN_CREDS_KEK` encrypts per-tenant Bullhorn creds at rest (Fernet MultiFernet, KEK-rotatable).
8. **BTE actions are always HITL.** No exceptions, ever. The agent never logs into BTE.

## Folder map
- `src/agent/` — LangGraph state machine, detectors, nodes
- `src/api/` — FastAPI routers (auth, alerts, HITL, SMS webhook, SES bounce webhook, onboarding)
- `src/db/` — SQLAlchemy models, session factories, RLS helpers. Per-tenant Bullhorn OAuth tokens live in `bullhorn_credentials` (one row per tenant, encrypted access + refresh tokens, plus per-tenant `rest_url`).
- `src/sms/` — Twilio client + inbound webhook + reply parser + conversation state
- `src/bullhorn/` — BH1 ATS REST API client (auth + ats.py only — no BTE)
- `src/email/` — AWS SES client + bounce handler (replaces Resend per ADR 002)
- `src/cache/` — Redis client wrapper (BhRestToken cache, rate-limit counters)
- `src/observability/` — Sentry init, structlog config, CloudWatch metrics emitter
- `src/utils/` — small helpers (`phone.py` for E.164 normalization)
- `src/worker/` — Bullhorn sync worker, scheduler (APScheduler), SLA timer (SQS)
- `src/config/` — Pydantic settings
- `migrations/versions/` — Alembic migrations (numbered, no skip)
- `web/` — React (Vite + Tailwind) HITL dashboard
- `tests/unit/` — pure logic tests, no DB
- `tests/integration/` — DB + LangGraph tests
- `tests/e2e/` — full-flow tests with real DB and mocked externals
- `tests/fixtures/` — sample timesheets, alerts, BH responses
- `infra/` — Terraform root for AWS
- `scripts/` — operational scripts (sandbox smoke, KEK gen, tenant bootstrap, etc.)
- `docs/` — see "Where to look" below
- `.cursor/rules/` — Cursor automatic rules; `.claude/agents/` — Claude Code sub-agents; `.claude/skills/` — Claude Code skills

## Sub-agents available (delegate proactively)
- `schema-architect` — designing tables, RLS policies, migrations
- `detector-builder` — writing alert detectors with tests
- `gateway-builder` — Bullhorn BH1 ATS REST adapter functions and OAuth flow
- `nodes-builder` — LangGraph nodes
- `test-writer` — writing tests before implementation
- `code-reviewer` — reviewing diffs before commit
- `sync-builder` — Bullhorn → Postgres sync worker
- `infra-architect` — Terraform, AWS, Dockerfiles, CI/CD
- `ses-builder` — AWS SES integration (replaces Resend)

## Skills available (Claude Code `/`-commands)
Granular: `db-up`, `db-reset`, `gen-kek`, `new-detector`, `new-migration`, `new-node`, `review-diff`, `rls-check`, `run-tests`, `trace-alert`, `verify-migration`.
High-level workflow: `add-feature`, `deploy`, `spec-review`.

## Definition of Done (every PR)
- [ ] Failing test written first (and seen failing)
- [ ] Implementation makes test pass
- [ ] `pytest -x` green for full suite
- [ ] `ruff check .` clean
- [ ] No `print()`, no commented-out code, no bare `# TODO` (must reference ticket / BRD section / spec doc)
- [ ] Type hints on every public function
- [ ] If touching DB: migration written; `alembic upgrade head` clean; `alembic downgrade -1 && upgrade head` reversible
- [ ] If multi-tenant table: RLS policy in same migration; RLS isolation test in `tests/integration/test_rls.py`
- [ ] `docs/v1-pilot-todos.md` updated to reflect new state
- [ ] One squash-merged PR; never push directly to `main`

## Where to look
| Question | File |
|---|---|
| What am I working on next? | `docs/v1-pilot-todos.md` |
| Why are we doing things this way? | `docs/v1-pilot-plan.md` + `docs/decisions/*.md` |
| How do I implement feature N? | `docs/plans/NN-*.md` |
| What prompt do I paste to drive feature N? | `docs/prompts/claude-code-prompts.md` (or `cursor-prompts.md`) |
| What are Bullhorn's gotchas? | `docs/bullhorn-api/README.md` |
| Group B status? | `docs/group-b-questions.md` + `docs/plans/14-group-b-detector.md` |
| Original BRD? | `docs/brd/` |
| Historical phase prompts / demos? | `docs/archive/` |

## Out of scope (do not build)
- BTE automation of any kind (Playwright, Selenium, RPA, AJAX replay)
- nBrain integration
- VMS reconciliation, invoice matching, collections, compliance agents
- Marketing site, brand assets
- AI Advisory Board
- Multi-region deployment (single AWS region for v1)
- Self-serve signup (sales-led for pilot)
