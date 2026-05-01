# Phase Prompt Library — Time Anomaly Agent

Prompts for Claude Code (main driver per phase) and Cursor (inline `Cmd+K` micro-edits) for every build phase.

## How to Use

- **Claude Code prompt** = the main driver per phase. Paste once, let it orchestrate the sub-agents.
- **Cursor inline prompts** = `Cmd+K` micro-edits within a phase, for tweaks that are faster inline than via Claude Code.
- After each phase, run `/review-diff` and `/run-tests`. Commit when green.
- Move to the next phase only after the current phase's acceptance criteria pass.

---

# PHASE 1 — Schema + RLS

**Goal:** Build the multi-tenant schema with RLS, models, migrations, RLS isolation tests, and demo seed.

> **Status: SHIPPED.** The prompt below has been retro-fitted to match what actually landed in `src/db/models.py` and migrations 001–006. Differences from the original prompt:
> - Cache tables are named `placements` and `timesheets` (not `placements_cache` / `timesheets_cache`).
> - Timesheet hours columns are `regular_hours`, `ot_hours`, `total_hours`, with `week_ending` (not `hours_reg` / `hours_ot` / `hours_total` / `period_end_date`).
> - Bullhorn credentials live in their own `bullhorn_credentials` table (migration 005), not on `tenants` as inline encrypted bytes.
> - `agent_alert_events` columns are `event_type`, `actor_type`, `actor_id`, `metadata`, `reversal_available`, `prior_state_snapshot`, `reverses_event_id` (no `node_name` / `state_before` / `state_after` / `payload`).
> - `agent_settings` row shape is `(tenant_id, agent_type, setting_key, setting_value)` with UNIQUE on the triple — not `(tenant_id, key)`.
> - `agent_alerts` uses `pay_period_start` (nullable) + `pay_period_end` (NOT NULL) — not a single `period_end_date`.
> - `sms_conversations` was specced here but **deferred to Phase 5** (see Phase 5 prereqs). It is NOT in the shipped schema.

## Claude Code prompt

```
Phase 1 — Schema + RLS.

Read CLAUDE.md, .cursor/rules/20-multi-tenant-rls.mdc, and .claude/agents/schema-architect.md before starting.

Build the database foundation. Use the schema-architect sub-agent for migrations and models, and the test-writer sub-agent for the RLS isolation tests. Use TDD where it makes sense (RLS tests before models is fine).

Tables to create (in this order, each its own migration):

1. tenants (platform-wide, no tenant_id):
   id UUID PK, name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, is_active BOOL,
   bullhorn_rest_url TEXT NULL (per-tenant cluster URL discovered at REST login),
   created_at, updated_at.
   (Note: encrypted Bullhorn credentials live in their own table — see #8 below.)

2. agent_settings (tenant-scoped):
   tenant_id UUID FK -> tenants, agent_type TEXT NOT NULL,
   setting_key TEXT NOT NULL, setting_value JSONB NOT NULL,
   created_at, updated_at.
   UNIQUE (tenant_id, agent_type, setting_key). Stores per-tenant
   TimeAnomalyConfig overrides under agent_type='time_anomaly'.

3. placements (tenant-scoped — local cache of Bullhorn ATS placements):
   id UUID PK, tenant_id UUID FK, bullhorn_id TEXT NOT NULL,
   candidate_name TEXT, candidate_phone TEXT, candidate_email TEXT,
   recruiter_user_id TEXT, client_corporation_id TEXT,
   employment_type TEXT, status TEXT, date_begin DATE, date_end DATE,
   raw_payload JSONB, last_synced_at TIMESTAMPTZ,
   created_at, updated_at.
   UNIQUE (tenant_id, bullhorn_id).

4. timesheets (tenant-scoped — local cache of Bullhorn Timesheet entity):
   id UUID PK, tenant_id UUID FK, placement_id UUID FK -> placements,
   bullhorn_id TEXT NOT NULL, week_ending DATE NOT NULL, status TEXT,
   regular_hours NUMERIC(8,2), ot_hours NUMERIC(8,2), total_hours NUMERIC(8,2),
   raw_payload JSONB, last_synced_at TIMESTAMPTZ,
   created_at, updated_at.
   UNIQUE (tenant_id, bullhorn_id).

5. agent_alerts (tenant-scoped):
   id UUID PK, tenant_id UUID FK, placement_id UUID FK,
   pay_period_start DATE NULL, pay_period_end DATE NOT NULL,
   alert_type TEXT NOT NULL (A1|A2|B|C_REG|C_OT|C_TOTAL|C_VARIANCE),
   severity TEXT NOT NULL (LOW|MEDIUM|HIGH), state TEXT NOT NULL
   (NEW|QUEUED|AGENT_PROCESSING|WAITING_REPLY|HITL_PENDING|RESOLVED),
   resolution TEXT NULL (EMPLOYEE_CORRECTED|AGENT_AUTO_RESOLVED|MANUALLY_RESOLVED|
   PERMANENT_EXCEPTION|CYCLE_EXCEPTION), opened_at, closed_at, resolved_at,
   created_at, updated_at.
   UNIQUE (tenant_id, placement_id, pay_period_end, alert_type) — idempotency key.

6. agent_alert_events (tenant-scoped, append-only — DB trigger blocks UPDATE/DELETE):
   id UUID PK, tenant_id UUID FK, alert_id UUID FK -> agent_alerts,
   event_type TEXT NOT NULL (e.g. 'node.send_sms', 'node.confirm_intent'),
   actor_type TEXT NOT NULL DEFAULT 'agent',
   actor_id TEXT NOT NULL DEFAULT 'time_anomaly',
   metadata JSONB NULL,
   reversal_available BOOL NOT NULL DEFAULT false,
   prior_state_snapshot JSONB NULL,
   reverses_event_id UUID NULL FK -> agent_alert_events(id),
   created_at TIMESTAMPTZ.
   No updated_at — append-only enforced at DB level.

7. exception_registry (tenant-scoped):
   id UUID PK, tenant_id UUID FK, agent_id TEXT, placement_id UUID FK NULL,
   alert_type TEXT, entity_type TEXT, entity_id TEXT,
   scope TEXT (PERMANENT|CYCLE), period_end_date DATE NULL
   (set for CYCLE), reason TEXT, approved_by TEXT, approved_at TIMESTAMPTZ,
   created_at, updated_at.
   CHECK: (scope='PERMANENT' AND period_end_date IS NULL)
       OR (scope='CYCLE'     AND period_end_date IS NOT NULL).

8. bullhorn_credentials (tenant-scoped, one row per tenant):
   id UUID PK, tenant_id UUID FK UNIQUE,
   encrypted_access_token TEXT NOT NULL,
   encrypted_refresh_token TEXT NOT NULL,
   token_expires_at TIMESTAMPTZ NOT NULL,
   rest_url TEXT NOT NULL,
   auth_code TEXT NULL,
   created_at, updated_at.
   Tokens encrypted via Fernet MultiFernet (KEK-versioned for rotation).

DEFERRED TO PHASE 5:
- sms_conversations — multi-turn conversation state for the "Not Active" branch.
  Add at the start of Phase 5 as the first migration of that phase.

For every tenant-scoped table:
- tenant_id UUID NOT NULL with FK to tenants(id)
- ENABLE ROW LEVEL SECURITY + FORCE ROW LEVEL SECURITY
- CREATE POLICY tenant_isolation USING (tenant_id = current_setting('app.tenant_id')::uuid)
- Index on (tenant_id, ...lookup_columns)
- updated_at auto-update trigger

Also build:
- src/db/database.py with get_tenant_session(tenant_id) async context manager that runs
  SET LOCAL app.tenant_id = '<uuid>' on entry, and get_platform_session() for tenants table.
- src/db/models.py with SQLAlchemy 2.x Mapped[] models for all 8 tables.
- src/config/settings.py — Pydantic settings reading from .env.
- alembic.ini and migrations/env.py wired to the async engine.
- tests/integration/test_rls.py with one test per multi-tenant table proving cross-tenant isolation.
- scripts/seed_demo.py — creates 1 demo tenant + 3 placements + 5 timesheets across periods, idempotent.

After implementation, run /verify-migration and /rls-check. Both must pass before closing the phase.
```

## Cursor inline prompts (Cmd+K)

- *In `migrations/versions/<file>.py`:* "Add the append-only trigger for `agent_alert_events` that raises on UPDATE or DELETE."
- *In `src/db/database.py`:* "Make `get_tenant_session` raise if `tenant_id` is None — never silently fall back to no RLS."
- *In `tests/integration/test_rls.py`:* "Add a parameterized test that loops over every tenant-scoped table and proves tenant B sees zero rows."
- *In `scripts/seed_demo.py`:* "Make this idempotent — use `ON CONFLICT DO NOTHING` for inserts."

## Acceptance

- ✅ `alembic upgrade head` clean, `/verify-migration` passes
- ✅ `/rls-check` passes — every multi-tenant table has an isolation test
- ✅ `/run-tests` all green
- ✅ Demo seed runs without error and is idempotent
- ✅ `/review-diff` returns APPROVED

---

# PHASE 2 — Detection Engine

**Goal:** Pure-logic detectors for A1, A2, B-stub, C with full unit test coverage.

## Claude Code prompt

```
Phase 2 — Detection Engine.

Read CLAUDE.md and .claude/agents/detector-builder.md before starting. Use the new-detector skill (/new-detector <name>) for each detector — it drives test-first TDD via test-writer then detector-builder.

Build in this order:

1. Shared scaffolding:
   - src/agent/detectors/__init__.py (exports)
   - src/agent/detectors/types.py — DetectContext dataclass (tenant_id, as_of_date,
     config: TimeAnomalyConfig) and AlertCandidate dataclass
   - src/agent/detectors/_helpers.py — has_open_alert_for_period(),
     has_active_suppression(), all reading from local DB only
   - src/agent/benchmarks.py — IBenchmarkProvider Protocol +
     HistoricalAverageProvider implementation (queries timesheets,
     returns expected hours per placement based on N-week lookback,
     N from agent_settings)

2. Detectors (one /new-detector call each):
   - /new-detector a1   — first miss for the period
   - /new-detector a2   — N+ consecutive missing periods (N from config)
   - /new-detector b    — STUB ONLY: raise NotImplementedError with
     # TODO(BRD: Group B — Unapproved Time, table truncated): ...
   - /new-detector c    — REG/OT/Total over limit + variance vs benchmark

3. Each detector must:
   - Be async, take DetectContext, return list[AlertCandidate]
   - Read only from local Postgres (no Bullhorn, no SMS)
   - Be idempotent — re-running same (tenant, placement, period) → same result
   - Skip if has_open_alert_for_period() returns True (no duplicates)
   - Skip if has_active_suppression() returns True
     (PERMANENT or CYCLE-for-this-period)
   - Have unit tests in tests/unit/test_detector_<name>.py covering:
       - Happy path (no anomaly → no candidates)
       - Each trigger condition
       - Permanent exception suppression
       - Cycle exception suppression
       - Duplicate alert suppression

4. Detector C extras:
   - REG limit + employee_type=W2 only → C_REG alert
   - OT limit + employee_type=W2 only → C_OT alert
   - Total limit + any employee_type → C_TOTAL alert
   - Variance: abs(actual - expected) / expected > tolerance → C_VARIANCE alert
   - Variance comparison_basis from agent_settings: employee | placement | role | client

After implementation, /run-tests unit must be all green.
```

## Cursor inline prompts

- *In a detector file:* "Add a guard at the top: if `ctx.config.disabled_detectors` includes this detector's name, return empty list immediately."
- *In `_helpers.py`:* "`has_active_suppression` should return False if the registry row's `period_end_date` is set and doesn't match `ctx.as_of_date`."
- *In `test_detector_c.py`:* "Add a test where REG hours are at exactly the limit — should NOT trigger (limit is exclusive)."
- *In `benchmarks.py`:* "If fewer than 3 historical periods exist, return None — don't compute variance on insufficient data."

## Acceptance

- ✅ All 4 detector files exist
- ✅ `/run-tests unit` all green
- ✅ B detector raises `NotImplementedError` with the BRD-tagged TODO
- ✅ Detectors do NOT import from `src/bullhorn` or `src/sms` (verify with grep)
- ✅ `/review-diff` APPROVED

---

# PHASE 3 — LangGraph State Machine

**Goal:** Wire the full Detect → Action → Wait → Escalate → Close flow with all nodes.

> **Status: SHIPPED as 3a / 3b / 3c.** See `git log` commits `a01f18a` (3a: state, audit, timers — 28 tests), `3a52fc9` (3b: read/route/comms-stub nodes — 83 tests), `4890427` (3c: action+verify nodes, graph wiring, e2e — 317 tests total).
>
> **Phase 3c known issue (resolve in Phase 4):** `close_alert` reads `state["alert_state"]` verbatim from whatever the predecessor set. When the BH-write sub-chain reaches `close_alert`, that value is `"AGENT_PROCESSING"` (from the BH-write nodes), which is wrong — it should be one of the five terminal resolution values (`EMPLOYEE_CORRECTED`, `AGENT_AUTO_RESOLVED`, `MANUALLY_RESOLVED`, `PERMANENT_EXCEPTION`, `CYCLE_EXCEPTION`). Fix is a `set_resolution_state` node placed between `verify_write` and `close_alert` (and equivalently before any other terminal close path that doesn't already set the resolution state). Captured in CLAUDE.md "Phase 4 known issues".

## Claude Code prompt

```
Phase 3 — LangGraph State Machine.

Read CLAUDE.md and .claude/agents/nodes-builder.md. Use the new-node skill
(/new-node <name>) for each node.

Build:

1. src/agent/state.py — TimeAnomalyAlertState TypedDict with all fields nodes
   need (alert_id, tenant_id, placement_id, period_end_date, alert_type, state,
   sms_conversation_id, employee_reply_choice, error_message, etc.)

2. Nodes (one /new-node per name). Group by category:

   READ / ROUTE (no Bullhorn, no SMS):
   - load_alert
   - run_detectors
   - parse_reply
   - route_branch (router function, not a state node)
   - close_alert

   COMMS (Twilio + Resend stubs for now — real impl in Phase 5/7):
   - send_sms
   - wait_for_reply
   - send_recruiter_email

   BULLHORN ATS WRITES (auto, must have confirm_intent + verify_write neighbors):
   - apply_charge_hold
   - release_charge_hold
   - update_placement_end_date
   - update_placement_status
   - add_placement_note

   RECHECK / VERIFY:
   - confirm_intent
   - verify_write

   HITL (BTE — agent never logs in, only queues):
   - request_human_dnw
   - request_human_reverse_dnw
   - escalate_to_hitl_full

3. src/agent/graph.py — wire the StateGraph with conditional edges:
   - load_alert → run_detectors → (any new alerts? → send_sms : END)
   - send_sms → wait_for_reply (graph pauses here, SLA timer scheduled)
   - resume from wait_for_reply → parse_reply → route_branch → ...
   - All Bullhorn write nodes have confirm_intent before, verify_write after
   - All HITL paths set state to HITL_PENDING and END
   - Use Postgres checkpointer (langgraph-checkpoint-postgres) for durability

4. src/agent/timers.py — schedule_sla_timer(alert_id, fire_at) sends a message
   to the SQS SLA-timer queue (localstack in dev) so the worker can wake the
   graph later. Worker is built in Phase 5.

5. Tests:
   - Unit tests per node in tests/unit/test_node_<name>.py
   - Integration test in tests/integration/test_graph_e2e.py that runs a
     full alert through every branch using fakes for SMS/Bullhorn

After implementation, /run-tests must be green.
```

## Cursor inline prompts

- *In `graph.py`:* "Add an explicit failure edge: any node that returns state with `error_message` set should route to `escalate_to_hitl_full`."
- *In `wait_for_reply.py`:* "Schedule the SLA timer with `fire_at = now + config.sla_minutes`. Read `sla_minutes` from agent_settings, default 1440."
- *In `confirm_intent.py`:* "If `state.dry_run` is True, log the intended action and skip the write. Set state.dry_run_skipped = True."
- *In `verify_write.py`:* "Read back the placement/charge from Bullhorn and assert the field matches the expected value. On mismatch, set `error_message` and route to escalate."

## Acceptance

- ✅ `src/agent/graph.py` compiles via `StateGraph(...).compile()`
- ✅ Every node has a unit test
- ✅ Integration e2e test runs a full alert through all branches
- ✅ Postgres checkpointer is wired
- ✅ Static check: every Bullhorn-write node has confirm_intent immediately before and verify_write immediately after in the graph definition
- ✅ `/run-tests` green, `/review-diff` APPROVED

---

# PHASE 4 — Bullhorn ATS Gateway (REST API only)

**Resolved 2026-05-01:** Timesheet IS a first-class BH1 ATS REST entity (Cortney + verified at <https://bullhorn.github.io/rest-api-docs/entityref.html#timesheet>). No more dual-mode fallback flag needed.

**Still open (resolve in this phase):** REG / OT hours split. `Timesheet.hoursWorked` is total only — drill `GET /meta/TimesheetVersion` and `GET /meta/TimesheetEntry` to find where the breakdown lives.

## Claude Code prompt

```
Phase 4 — Bullhorn ATS Gateway (REST API only).

Read CLAUDE.md, .claude/agents/gateway-builder.md, and
docs/bullhorn-api/README.md (the local API source of truth) before
starting. Use the gateway-builder sub-agent.

CRITICAL: ATS only. Do NOT write any code that touches BTE, mypeoplenet.com,
bte.bullhornstaffing.com, Playwright, Selenium, or any browser automation.
BTE is HITL-only — those flows are handled by request_human_dnw nodes.

Build:

1. src/bullhorn/auth.py:
   - OAuth 2.0 authorization-code → access/refresh token → REST login
     → BhRestToken (3-step flow per docs/bullhorn-api/README.md §1)
   - Token cache per tenant_id in memory, TTL = expires_in - 60s
   - On 401: refresh access_token via grant_type=refresh_token, then re-do
     the REST login step to get a fresh BhRestToken
   - Per-tenant credentials read from the bullhorn_credentials table
     (encrypted_access_token, encrypted_refresh_token, token_expires_at,
     rest_url) and decrypted via Fernet MultiFernet (current key + optional
     previous key for rotation)
   - Cache the per-tenant restUrl returned by REST login — different
     Bullhorn customers land on different cluster URLs

2. src/bullhorn/crypto.py:
   - encrypt_credentials(plain: str) -> str
   - decrypt_credentials(encrypted: str) -> str
   - Reads BULLHORN_CREDS_KEK from settings (and optional
     BULLHORN_CREDS_KEK_PREVIOUS for rotation)
   - MultiFernet so a rotation can roll the KEK without re-encrypting
     historical rows in one shot

3. src/bullhorn/exceptions.py:
   - BullhornAuthError, BullhornNotFound, BullhornRateLimited,
     BullhornServerError, BullhornValidationError

4. src/bullhorn/models.py — typed dataclasses:
   - Placement, PlacementStatus enum, Note, BillableCharge, Timesheet,
     TimesheetVersion (all with the fields we actually use, not the full
     Bullhorn schema). Match the field list in
     docs/bullhorn-api/README.md §3 + §5.

5. src/bullhorn/ats.py — async functions, all take tenant_id: UUID:
   - get_placement(tenant_id, placement_id) -> Placement
   - get_placement_timesheets(tenant_id, placement_id) -> list[Timesheet]
     using GET /query/Timesheet?where=placement.id=<id>&fields=...&orderBy=-endDate
     (per docs/bullhorn-api/README.md §3.get_placement_timesheets)
   - update_placement_end_date(tenant_id, placement_id, end_date, dry_run=False) -> WriteResult
   - update_placement_status(tenant_id, placement_id, status, dry_run=False) -> WriteResult
     (status: Completed | Terminated | Resigned — verify exact strings via
     GET /options/PlacementStatusLookup or GET /meta/Placement)
   - add_placement_note(tenant_id, placement_id, body, recruiter_user_id=None, dry_run=False) -> WriteResult
     (Note→Placement association may need a separate
     PUT /entity/Note/<noteId>/placements/<placementId> call — verify via
     GET /meta/Note before relying on inline `placements`)
   - set_charge_hold(tenant_id, billable_charge_id, reason, dry_run=False) -> WriteResult
     (BillableCharge is not in public REST docs — discover field shape via
     GET /meta/BillableCharge first)
   - release_charge_hold(tenant_id, billable_charge_id, dry_run=False) -> WriteResult

6. Every write function:
   - Has a verify_<action>(tenant_id, ...) read function that the graph's
     verify_write node calls after the write
   - Has a dry_run mode that logs intended payload and returns
     WriteResult(dry_run=True) without calling Bullhorn

7. Phase 4 metadata + open-question fetches (run ONCE in this phase, capture
   findings in docs/bullhorn-api/README.md):
   - GET /meta/TimesheetVersion and GET /meta/TimesheetEntry — find where
     REG / OT hours split lives (currently only `hoursWorked` total is known)
   - GET /meta/Placement — confirm exact PlacementStatus enum strings
   - GET /meta/BillableCharge — confirm BillableCharge field shape
   - GET /meta/Note — confirm Note→Placement association mechanism
   Update docs/bullhorn-api/README.md with the findings.

8. Add the set_resolution_state node (Phase 3c known issue — see
   nodes-builder.md "PLANNED FOR PHASE 4"):
   - src/agent/nodes/set_resolution_state.py
   - Maps the path the alert took to one of EMPLOYEE_CORRECTED,
     AGENT_AUTO_RESOLVED, MANUALLY_RESOLVED, PERMANENT_EXCEPTION,
     CYCLE_EXCEPTION based on state. Writes that value onto
     state["alert_state"].
   - Wire into src/agent/graph.py: insert between verify_write and
     close_alert on the BH-write sub-chain. Insert before close_alert on
     any other terminal path that doesn't already set the resolution.
   - Drop the TODO(Phase 4) marker in src/agent/nodes/close_alert.py once
     this lands.

9. Tests in tests/unit/test_bullhorn_ats.py:
   - Use respx to mock httpx
   - Cover: success, 401 → refresh + retry, 404, 429 (rate limit, with backoff),
     5xx (with retry up to 3), validation errors
   - One test per function
   tests/unit/test_node_set_resolution_state.py covers the mapping rules.

NEVER hit real Bullhorn from tests.

After implementation, /run-tests unit green and /review-diff APPROVED.
```

## Cursor inline prompts

- *In `auth.py`:* "Cache the BhRestToken per tenant in memory (dict), TTL = expiry minus 60s safety margin."
- *In `ats.py`:* "Add a `_ats_call(tenant_id, method, path, **kwargs)` helper that all functions use — handles auth, retries, error mapping in one place."
- *In `models.py`:* "PlacementStatus enum should match Bullhorn's exact strings — verify against the metadata endpoint."
- *In `test_bullhorn_ats.py`:* "Add a test for the auth-refresh path: first call returns 401, refresh succeeds, retry returns 200."

## Acceptance

- ✅ All 7 functions implemented
- ✅ All have respx-mocked tests
- ✅ Auth flow handles refresh-on-401 (refresh access token + re-do REST login)
- ✅ Per-tenant `bullhorn_credentials` row read + decrypted via Fernet MultiFernet
- ✅ Per-tenant `restUrl` cached; tested with two tenants on different cluster URLs
- ✅ `set_resolution_state` node added; close_alert TODO(Phase 4) removed; e2e tests now end with `state` set to a real resolution value, not `AGENT_PROCESSING`
- ✅ Phase 4 metadata findings (TimesheetVersion / TimesheetEntry / Placement / BillableCharge / Note) recorded in `docs/bullhorn-api/README.md`
- ✅ No code in `src/` references BTE URLs (`mypeoplenet.com`, `bte.bullhornstaffing.com`) — verify with grep
- ✅ `/run-tests unit` green, `/review-diff` APPROVED

---

# PHASE 5 — Twilio SMS (in + out) + Conversation State

**Goal:** Outbound SMS, inbound webhook, multi-turn conversation state for the "Not Active" branch, and the SLA-timer SQS worker.

**Prerequisite (do this first as the opening migration of Phase 5):** Add the `sms_conversations` table — it was specced in Phase 1 but deferred. The table is required by `src/sms/conversation.py` below.

## Claude Code prompt

```
Phase 5 — Twilio SMS + Conversation State + SLA Worker.

Read CLAUDE.md. Build all of these:

0. Add the sms_conversations table (Phase 1 carry-over):
   - Migration 007 (or next sequential number): create the table.
   - Schema:
       id UUID PK, tenant_id UUID FK -> tenants, alert_id UUID FK -> agent_alerts,
       phone_number TEXT, conversation_state TEXT
       (AWAITING_INITIAL|AWAITING_END_DATE|AWAITING_END_REASON|COMPLETED|TIMED_OUT),
       turns JSONB DEFAULT '[]'::jsonb, last_inbound_at TIMESTAMPTZ,
       last_outbound_at TIMESTAMPTZ, created_at, updated_at.
   - tenant_id NOT NULL, RLS enabled + forced, tenant_isolation policy,
     index on (tenant_id, phone_number, conversation_state).
   - SmsConversation ORM model in src/db/models.py.
   - RLS isolation test in tests/integration/test_rls.py.

1. src/sms/twilio_client.py:
   - send_sms(tenant_id, to_phone, body, *, alert_id) -> message_sid
   - Uses Twilio SDK
   - Logs the outbound SMS as an agent_alert_event with phone redacted

2. src/sms/templates.py — outbound SMS bodies:
   - first_miss_initial_sms(period_end_date, candidate_name)
   - consecutive_miss_sms(...)
   - bte_link_sms(bte_url)
   - hours_over_limit_sms(period_end_date, candidate_name)
   - gather_end_date_sms()
   - gather_end_reason_sms()
   - All accept template params, no hard-coded customer-specific text

3. src/sms/webhook.py:
   - FastAPI router POST /api/v1/sms/inbound
   - Validates Twilio signature (raise 403 on mismatch)
   - Looks up the active sms_conversation by phone_number + alert open
   - Dispatches to conversation handler based on conversation_state
   - Returns TwiML response (or 204 with no body)

4. src/sms/conversation.py:
   - handle_inbound_reply(tenant_id, conversation_id, body) -> next_action
   - State transitions:
     AWAITING_INITIAL: parses "1"/"2"/"3"/"4", sets employee_reply_choice on alert,
       resumes graph from wait_for_reply
     AWAITING_END_DATE: parses date, stores in conversation.turns,
       transitions to AWAITING_END_REASON, sends gather_end_reason_sms
     AWAITING_END_REASON: parses "1"/"2"/"3"/"4", maps to placement status,
       resumes graph
   - Friendly fallback for unrecognized replies (sends a clarification SMS,
     does NOT advance state, does NOT resume graph)

5. src/worker/sla_timer_worker.py:
   - Long-running async loop polling SQS sla-timer queue
   - On message: load alert, resume the LangGraph from wait_for_reply with
     timeout signal
   - Idempotent: dedupe by SQS message attributes
   - Graceful shutdown on SIGTERM

6. Tests:
   - tests/unit/test_sms_conversation.py — full multi-turn simulation,
     no real Twilio, all state transitions
   - tests/integration/test_sms_webhook.py — POST to webhook with fake
     Twilio signature, assert state advances and outbound SMS queued
   - tests/integration/test_sla_worker.py — put a fake SQS message,
     run worker for one tick, assert graph resumed

NEVER send real SMS from tests. Patch the Twilio client.

After implementation, /run-tests green and /review-diff APPROVED.
```

## Cursor inline prompts

- *In `webhook.py`:* "Use `RequestValidator` from twilio.request_validator to verify the X-Twilio-Signature header against the full URL + body."
- *In `conversation.py`:* "If the user replies anything outside `[1234]` for AWAITING_INITIAL, send a clarification SMS once and stay in state. After 2 clarifications, escalate to HITL."
- *In `templates.py`:* "All template functions return a string and have a corresponding test that snapshot-compares the rendered output."
- *In `sla_timer_worker.py`:* "On message processing failure, do NOT delete the SQS message — let it return to the queue and retry. Log the failure."

## Acceptance

- ✅ Webhook validates signatures and rejects bad ones
- ✅ "Not Active" multi-turn conversation tested end-to-end with fake Twilio
- ✅ SLA worker resumes a paused graph
- ✅ `/run-tests` green
- ✅ `/review-diff` APPROVED

---

# PHASE 6 — HITL Dashboard

**Goal:** React + Vite dashboard with queue, alert detail, BTE deeplink, three closure buttons. Most important UI in the product.

## Claude Code prompt

```
Phase 6 — HITL Dashboard.

Read CLAUDE.md. Build a React + Vite dashboard at web/ that lets a human
take an alert from NEW to RESOLVED entirely through the UI.

Backend (src/api/hitl.py):
1. FastAPI router /api/v1/alerts:
   - GET /alerts?state=&severity=&assigned_to_me — paginated queue
   - GET /alerts/{id} — full detail incl. SMS conversation transcript and
     event history (last 200 events)
   - POST /alerts/{id}/confirm-bte-action — body: {action: "marked_dnw" |
     "reversed_dnw"}. Records human confirmation, resumes graph.
   - POST /alerts/{id}/resolve — body: {resolution: "MANUALLY_RESOLVED" |
     "PERMANENT_EXCEPTION" | "CYCLE_EXCEPTION", note: ""}.
     Closes the alert with the chosen resolution. If exception, writes to
     exception_registry.
   - GET /alerts/{id}/bte-deeplink — returns a pre-filled BTE URL
     (https://www.mypeoplenet.com/...?AssignmentNo=X&WeekEnding=Y)
2. JWT auth required. JWT secret in env. Role check: viewer | manager | admin.
3. All endpoints tenant-scoped via JWT claim.

Frontend (web/, scaffold with `npm create vite@latest -- --template react-ts`):
1. Pages:
   - /login (email + password → JWT)
   - /queue — table: severity, type, employee, period, age (color-coded
     by SLA), state. Click row → detail.
   - /alerts/:id — alert detail:
     - Metadata card (employee, placement, period, type, severity, state)
     - Recommended action card (e.g. "Mark DNW for week ending YYYY-MM-DD"
       with "Open in BTE" button — opens deeplink in new tab)
     - SMS conversation transcript (chronological, agent on left, employee
       on right)
     - Audit timeline (all agent_alert_events, collapsible)
     - Three resolution buttons (only when state is HITL_PENDING):
       "I marked it DNW"
       "Manually resolved"
       "Permanent exception"
       "Cycle exception"
     - Each button opens a confirmation modal with optional note field

2. Use react-router for routing, fetch (or react-query) for API calls,
   Tailwind for styling (or plain CSS, your choice — keep it clean,
   no unnecessary libraries).

3. Tests:
   - Backend: tests/integration/test_hitl_api.py — all endpoints, auth,
     RLS scoping
   - Frontend: skip unit tests for v1, smoke-test by running locally
     and walking the queue → detail → resolve flow

After implementation: /run-tests green for backend, manual smoke test of the
dashboard documented in docs/hitl-smoke-test.md.
```

## Cursor inline prompts

- *In `web/src/pages/AlertDetail.tsx`:* "Add a copy-to-clipboard button next to the BTE deeplink — useful when the user already has BTE open."
- *In `src/api/hitl.py`:* "POST /alerts/{id}/resolve must verify the current alert state is HITL_PENDING — reject with 409 if it's already RESOLVED."
- *In `web/src/pages/Queue.tsx`:* "Color-code the age column: <30min green, 30–120min amber, >120min red."
- *In `tests/integration/test_hitl_api.py`:* "Add a test that user from tenant A cannot fetch an alert from tenant B — must return 404 (not 403, to avoid info leak)."

## Acceptance

- ✅ Login → queue → detail → resolve loop works end to end
- ✅ BTE deeplink opens with the right placement + week pre-filled
- ✅ Three resolution buttons work and write to `exception_registry` when applicable
- ✅ Cross-tenant access returns 404
- ✅ `/run-tests integration` green
- ✅ `/review-diff` APPROVED

---

# PHASE 7 — Email (Resend)

**Goal:** Recruiter email channel for consecutive-miss escalation, agent-ended-placement notice, and biz outreach requests.

## Claude Code prompt

```
Phase 7 — Email Channel via Resend.

Read CLAUDE.md. Build:

1. src/email/resend_client.py:
   - send_email(tenant_id, to_email, subject, body_html, body_text, *, alert_id)
   - Uses Resend SDK
   - Idempotent: check (alert_id, template_key) already sent → no-op

2. src/email/templates.py — email templates (HTML + plain text variants):
   - consecutive_miss_recruiter(placement, candidate, period_end)
   - consecutive_miss_employee(...)
   - agent_ended_placement_recruiter(...)
   - contact_candidate_to_end_placement(...)
   - biz_outreach_request_recruiter(...)
   - All read from message_templates table for per-tenant override
     (or fall back to platform default)

3. src/db/models.py — add message_templates table:
   tenant_id (NULL = platform default), template_key, language, subject,
   body_html, body_text, is_active, created_at, updated_at.
   UNIQUE (tenant_id, template_key, language) where tenant_id NULL collated
   appropriately.
   Migration with RLS (tenant-scoped rows enforced; platform rows readable
   by all tenants but only writable by super_admin).

4. Wire into the graph:
   - The send_recruiter_email node now actually sends
   - The escalate_to_hitl_full path sends biz_outreach_request_recruiter
     before queueing in dashboard

5. Tests:
   - tests/unit/test_email_templates.py — render snapshots
   - tests/integration/test_email_send.py — uses respx to mock Resend,
     verifies idempotency

NEVER send real email from tests.

After implementation, /run-tests green and /review-diff APPROVED.
```

## Cursor inline prompts

- *In `resend_client.py`:* "If `RESEND_API_KEY` is not set in env, log a warning and skip the send (do not raise) — keeps local dev usable without Resend creds."
- *In `templates.py`:* "Templates should accept a `dict[str, Any]` of context vars and render via Jinja2 — not f-strings — so per-tenant overrides can use proper template syntax."
- *In `test_email_send.py`:* "Test that calling send_email twice with the same `(alert_id, template_key)` results in only one Resend call."

## Acceptance

- ✅ All 5 templates render cleanly
- ✅ Idempotent sends verified
- ✅ message_templates table seeded with platform defaults
- ✅ `/run-tests` green
- ✅ `/review-diff` APPROVED

---

# PHASE 8 — End-to-End + Bullhorn Sandbox Smoke Test

**Goal:** Three full e2e tests covering the main branches, plus a real Bullhorn sandbox smoke test.

## Claude Code prompt

```
Phase 8 — End-to-End and Smoke Test.

Read CLAUDE.md. Build:

1. tests/e2e/test_full_flow_employee_corrected.py:
   - Seeds a missing timesheet
   - Detector creates A1 alert
   - SMS sent (mocked Twilio captures the body)
   - Inbound webhook with reply "1"
   - BTE link SMS sent
   - Mock confirmation that employee entered time (timesheets row
     status=Submitted)
   - Alert closes with resolution=EMPLOYEE_CORRECTED

2. tests/e2e/test_full_flow_human_dnw.py:
   - Same seed
   - Reply "2" → state goes to HITL_PENDING with recommended action
     "Mark DNW"
   - HITL API call POST /alerts/{id}/confirm-bte-action with marked_dnw
   - Alert closes with resolution=AGENT_AUTO_RESOLVED (since human action
     was the missing piece, the rest auto-resolved)

3. tests/e2e/test_full_flow_not_active.py:
   - Same seed
   - Reply "3"
   - Multi-turn: agent asks last date, agent asks reason
   - Maps reason to status=Completed
   - Bullhorn API: update_placement_end_date + update_placement_status +
     add_placement_note all called (mocked)
   - Alert closes with resolution=AGENT_AUTO_RESOLVED

4. scripts/smoke_test_bullhorn_sandbox.py:
   - Reads BULLHORN_SANDBOX_* env vars
   - Reads + writes one canary placement to verify auth + write paths work
   - Refuses to run unless ENVIRONMENT=staging or sandbox

5. docs/demo-script.md:
   - Step-by-step walkthrough showing all three branches in the dashboard
   - Includes screenshots placeholders
   - Includes the SMS reply flow

6. README.md (root):
   - One-page setup: clone, .env, /db-up, /run-tests, demo
   - Architecture diagram (ASCII or link to Mermaid)
   - Status: Phase 8 complete, ready for pilot

After implementation, /run-tests green for unit + integration + e2e.
Smoke test runs only manually against a sandbox.
```

## Cursor inline prompts

- *In `test_full_flow_*.py`:* "Use a real Postgres test DB, real LangGraph, fake Twilio + fake Bullhorn (respx). Real LLM only behind an explicit pytest marker."
- *In `smoke_test_bullhorn_sandbox.py`:* "Read the canary placement, then update it with a no-op (set end_date to itself), then read again and verify. Never modify a real placement."
- *In `docs/demo-script.md`:* "Include a 'reset between demos' section: how to use /db-reset and re-seed."
- *In `README.md`:* "Add a 'Known Limitations' section — Group B detection is stubbed, BTE actions are HITL-only, no MFA support yet on Bullhorn service accounts."

## Acceptance

- ✅ All three e2e tests pass
- ✅ Smoke test runs cleanly against sandbox (manual only)
- ✅ Demo script lets a non-engineer walk through all three branches
- ✅ README ready to share with pilot customers
- ✅ `/run-tests` green, `/review-diff` APPROVED

---

# Cross-Phase Patterns to Use

These short prompts work in any phase:

| Situation | Prompt |
|---|---|
| Confused output / wrong direction | "Read CLAUDE.md again. Restate the rule you're about to violate, then retry." |
| Tests failing, root cause unclear | "Run `/run-tests <suite>` and paste the first failing test verbatim. Identify the root cause before changing any code." |
| Need to skip ahead temporarily | "Stub `<thing>` with a clear `# TODO(BRD: <section>): ...` comment and matching test that asserts NotImplementedError." |
| About to commit | "Run `/review-diff`. Fix every blocker. Re-run until APPROVED. Then suggest a commit message." |
| Resuming a session | "We're continuing the Time Anomaly Agent build. Read CLAUDE.md and the latest commit message. Then tell me what phase we're in and what the next concrete task is." |
