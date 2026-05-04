# Time Anomaly Agent — v1 Pilot Plan (North Star)

**Status:** Step A in progress (planning artifacts). Step B (code) starts next session on user "B green".
**Last updated:** 2026-05-03
**Owner:** Raviteja Annam

---

## 1. Why this product exists

Staffing agencies place contractors at client jobs. Every week each contractor must submit a timesheet. Today recruiters chase missing/wrong timesheets manually — phone, email, Slack — and it doesn't scale. The agent automates the chase, talks to the contractor over SMS, and resolves what it can; only the irreducibly human-judgment cases land in a HITL dashboard.

We are NOT building:
- A Bullhorn replacement
- BTE automation (regulatory hard line)
- nBrain / VMS / invoice / compliance integrations
- A marketing site

## 2. Who uses it

| Persona | Channel | What they do |
|---|---|---|
| Contractor | Twilio SMS | Replies to a 4-option menu. No UI access. |
| Recruiter (at agency) | AWS SES email + dashboard read-only | Notified when contractor commits to submit. |
| HITL Ops / Manager (at agency) | React dashboard | Resolves escalations, attests to BTE actions. |
| Tenant Admin (at agency) | Direct DB / future UI | Adds/removes dashboard users. |
| Platform Operator (us) | Shell + CloudWatch + Sentry | Onboards tenants, watches infra health. |

## 3. Stack (locked)

```
External: Twilio (SMS) + AWS SES (email) + Bullhorn BH1 ATS (read/write) + BTE (HITL only)
Edge:     Route 53 → ACM cert → ALB
Compute:  ECS Fargate (API task + worker task)
Data:     RDS Postgres 16 (app data) + ElastiCache Redis (token + rate-limit cache)
Queue:    SQS (SLA timer)
Secrets:  AWS Secrets Manager
Bounce:   SNS subscribed to SES events
Observ.:  CloudWatch Logs + Metrics; Sentry on top
CI/CD:    GitHub Actions
IaC:      Terraform (single root in infra/)
```

Estimated pilot run cost: **~$170/mo** (AWS ~$130, Sentry $20, Twilio $20).

## 4. Workflow loop (every feature, every time)

```
1. Pick next TODO from docs/v1-pilot-todos.md
2. Read its plan in docs/plans/NN-*.md
3. Open the matching prompt in docs/prompts/claude-code-prompts.md
4. Paste prompt into Claude Code (or Cursor)
5. Agent creates feature/<name> branch, writes failing test first, then code
6. Run tests locally; review diff
7. git push; open PR
8. CI runs (pytest -x + alembic check + ruff)
9. code-reviewer sub-agent (or human) approves
10. Squash-merge to main; branch auto-deletes
11. GitHub Actions deploys to ECS (after Step C)
12. Update docs/v1-pilot-todos.md → next item
```

Discipline: **never** push directly to `main`; **never** skip the failing-test-first step; **never** merge with red CI.

## 5. Phasing

### Step A — Planning artifacts (this session, no code)

Files in `docs/`, `.cursor/rules/`, `.claude/agents/`, `.claude/skills/`. No `src/`, no `tests/`, no `migrations/` touched. ~33 files.

### Step B — Local code (next session, "B green")

Five feature branches, in order, each PR-merged to `main`:

1. `feature/schema-sync-cols` — migration `011_sync_columns.py`
2. `feature/bh-note-verify` — sandbox script confirming Note→Placement
3. `feature/phone-normalization` — `src/utils/phone.py`
4. `feature/sync-worker` — `src/worker/bullhorn_sync.py`
5. `feature/scheduler` — `src/worker/scheduler.py`

**Stop after #5 and demo locally** against Raviteja's Bullhorn sandbox. Real placements, real timesheets, real detector firings, real alerts in the local dashboard. Zero AWS spend yet.

### Step C — Containerize, infra, deploy (later)

6. `feature/containerize` — Dockerfile + Dockerfile.worker + .dockerignore + /health
7. `feature/terraform-infra` — `infra/*.tf`
8. `feature/aws-ses` — replace `src/email/resend_client.py` with `src/email/ses_client.py`
9. `feature/redis-token-cache` — multi-replica-safe BhRestToken cache
10. `feature/sentry-cloudwatch` — error + log shipping
11. `feature/ci-cd` — `.github/workflows/ci.yml` + `deploy.yml`
12. `feature/deploy-runbook` — `docs/runbooks/deploy.md` + first deploy
13. `feature/tenant-onboarding` — bootstrap script + minimal admin UI

After #13: real production SaaS, single tenant onboarded, A1/A2/C live, Group B parked.

### Step D — v1.1 (after team answers Group B)

14. `feature/group-b-detector` — implement once spec is approved.

## 6. Calendar critical path

| Item | Lead time | Start |
|---|---|---|
| Twilio 10DLC brand + campaign registration | 1–2 weeks | Day 0 |
| AWS account + IAM admin | 1 hour | Day 0 |
| Sentry + Resend→SES + domain | 1 hour | Day 0 |
| Group B answers from team | ~24h | Day 0 |
| Step A artifacts | 1 session | Now |
| Step B code | ~5 days | After "B green" |
| Step C deploy | ~5 days | After Step B demo |

Total wall-clock to first paying customer: **~3 weeks** if Twilio cooperates.

## 7. Success criteria for "v1 pilot launched"

- [ ] One real tenant (staffing agency) bootstrapped in production
- [ ] Sync worker pulling their Bullhorn data every 4h, idempotent
- [ ] Detector sweeps firing A1/A2/C on real data
- [ ] Outbound SMS reaching real contractors (Twilio 10DLC clear)
- [ ] Outbound email reaching real recruiters (SES domain verified)
- [ ] HITL dashboard accessible at `https://hitl.<domain>` with TLS
- [ ] Cross-tenant isolation proven by test
- [ ] Append-only audit log in `agent_alert_events` for every node transition
- [ ] CloudWatch dashboard showing alert volume, sync success, response rate
- [ ] Sentry alerts wired to a human's inbox/phone
- [ ] One full deploy via `git push` to main triggers CI → ECS update
- [ ] `terraform apply` is idempotent and produces no drift on second run

## 8. Hard rules (carried from CLAUDE.md, restated)

1. Multi-tenant from day 1. Every business table has `tenant_id` + RLS.
2. No code without a failing test first.
3. No mock/fixture data in `src/`.
4. Every Bullhorn write preceded by `confirm_intent`, followed by `verify_write`.
5. Every graph node writes one `agent_alert_events` row.
6. Detectors are idempotent.
7. No secrets in code or git.
8. BTE actions are always HITL. No exceptions, ever.

Anything that violates these gets rejected at code-review.

## 9. Where to look

| Question | File |
|---|---|
| What am I working on? | `docs/v1-pilot-todos.md` |
| Why are we doing it this way? | `docs/decisions/*.md` |
| How do I implement feature N? | `docs/plans/NN-*.md` |
| What prompt do I paste? | `docs/prompts/claude-code-prompts.md` |
| What are Bullhorn's gotchas? | `docs/bullhorn-api/README.md` |
| What rules must I follow? | `CLAUDE.md` + `.cursor/rules/*.mdc` |
| Group B status? | `docs/group-b-questions.md` + `docs/plans/14-group-b-detector.md` |
| Historical / pre-v1 docs? | `docs/archive/` (Phase 1–8 prompts, demos, smoke tests) |
