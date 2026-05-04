# v1 Pilot — TODO Tracker

**Single source of truth.** Updated with every PR.

Status legend: `pending` | `in-progress` | `blocked` | `done`
Branch convention: `feature/<short-name>` — squash-merged to `main`, deleted after merge.

---

## In progress
*(none — Step A in progress, see plan-file ToDos)*

## Up next (Step B — local code)

| # | Feature | Branch | Plan | Effort | Status |
|---|---|---|---|---|---|
| 1 | Schema additions for sync | `feature/schema-sync-cols` | [01](plans/01-schema-additions.md) | 0.5d | pending |
| 2 | Bullhorn Note→Placement verify | `feature/bh-note-verify` | [02](plans/02-bullhorn-note-verify.md) | 0.5d | pending |
| 3 | Phone E.164 normalization | `feature/phone-normalization` | [03](plans/03-phone-normalization.md) | 0.5d | pending |
| 4 | Bullhorn → Postgres sync worker | `feature/sync-worker` | [04](plans/04-bullhorn-sync.md) | 2–3d | pending |
| 5 | Scheduler (APScheduler) | `feature/scheduler` | [05](plans/05-scheduler.md) | 1d | pending |

**STOP after #5 — demo locally before any AWS spend.**

## Up next (Step C — infra & deploy)

| # | Feature | Branch | Plan | Effort | Status |
|---|---|---|---|---|---|
| 6 | Containerize | `feature/containerize` | [06](plans/06-containerize.md) | 0.5d | pending |
| 7 | Terraform infra | `feature/terraform-infra` | [07](plans/07-terraform-infra.md) | 1.5d | pending |
| 8 | AWS SES (replace Resend) | `feature/aws-ses` | [08](plans/08-aws-ses-integration.md) | 0.5d | pending |
| 9 | Redis token cache | `feature/redis-token-cache` | [09](plans/09-redis-token-cache.md) | 0.5d | pending |
| 10 | Sentry + CloudWatch | `feature/sentry-cloudwatch` | [10](plans/10-sentry-cloudwatch.md) | 0.5d | pending |
| 11 | CI/CD | `feature/ci-cd` | [11](plans/11-ci-cd-workflow.md) | 0.5d | pending |
| 12 | Deploy runbook + first deploy | `feature/deploy-runbook` | [12](plans/12-deploy-runbook.md) | 1d | pending |
| 13 | Tenant onboarding | `feature/tenant-onboarding` | [13](plans/13-tenant-onboarding.md) | 1d | pending |

## Blocked

| # | Feature | Reason | Plan |
|---|---|---|---|
| 14 | Group B detector | Awaiting team answers to 15 questions (sent 2026-05-03) | [14](plans/14-group-b-detector.md) — see also [questions](group-b-questions.md) |

## Done

*(none yet — track each merged PR here with date + commit SHA)*

---

## Parallel non-code tasks (Raviteja)

| Task | Status | Lead time |
|---|---|---|
| AWS account + IAM admin user + `aws configure` | pending | 1h |
| Twilio signup + buy US number + **start 10DLC registration** | pending | 30m + 1–2 wk wait |
| AWS SES — sign up + verify production domain (move out of sandbox) | pending | 1h + waiting |
| Sentry signup + project | pending | 10m |
| Pick + register domain (e.g. `hitl.newburypartners.com`) | pending | 10m |
| Send 15 Group B questions to team | pending | 5m — see `group-b-questions.md` |

---

## Workflow reminders

- Read `docs/v1-pilot-plan.md` if you've been away >1 day.
- Read the relevant `plans/NN-*.md` before starting any branch.
- Use `docs/prompts/claude-code-prompts.md` to drive each feature — don't free-form.
- Every PR: failing test first, then code, then RLS test if multi-tenant table touched.
- Update this file in the same PR that closes a TODO.
