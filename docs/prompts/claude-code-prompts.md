# Claude Code prompts — copy/paste, one per feature

Each prompt below is **self-contained**. Paste it into Claude Code as a fresh session. The agent reads the referenced plan, follows the workflow loop, opens the right branch, writes failing tests first, then code, runs tests, and offers a PR.

**Prerequisites Claude assumes:**
- You're in the project root: `/Users/jacksparrow/SANBOX_WORK/time-anomaly-agent`
- `main` is checked out and clean
- Postgres + LocalStack are running (`docker compose up -d`)
- All env vars in `.env` populated (per `.env.example` + your overrides)

**The workflow loop the agent will follow** (from `docs/v1-pilot-plan.md` §4):

1. Read the referenced plan doc
2. `git checkout -b feature/<name>` from `main`
3. Delegate to the named sub-agent
4. Failing tests written FIRST
5. Implementation; iterate until tests pass
6. `pytest -x` full suite green
7. `ruff check .` clean
8. Commit (one logical commit; use a descriptive message)
9. Update `docs/v1-pilot-todos.md`
10. Print the diff summary and ask for review before pushing/PR

---

## How to use this file

When you want to start a feature, scroll to its section, copy the entire ```prompt``` block, and paste it into a fresh Claude Code session in the project root.

After Claude finishes:
- Review the diff
- If happy: `git push -u origin feature/<name>` and open a PR
- CI runs; if green and you approve: squash-merge to `main`
- Branch auto-deletes; deploy job (after Step C) runs

---

## Step B prompts (local code, no AWS yet)

### Feature 01 — Schema additions

```prompt
You are working on the Time Anomaly Agent project at /Users/jacksparrow/SANBOX_WORK/time-anomaly-agent.

Read these files in order before doing anything:
1. CLAUDE.md (the hard rules)
2. docs/v1-pilot-plan.md (workflow loop)
3. docs/plans/01-schema-additions.md (this feature's spec)

Then execute that plan exactly:
- Create branch feature/schema-sync-cols from main
- Delegate to the schema-architect sub-agent for the migration
- Failing tests FIRST (the 6 tests listed in the plan), then the migration
- Run alembic upgrade head, downgrade -1, upgrade head — must be clean
- Run alembic check
- Run pytest -x — must be green
- Run ruff check .
- Update docs/v1-pilot-todos.md (move feature 1 to Done with date + commit SHA)
- Commit, then PRINT the diff summary and STOP. Don't push or open a PR yet — I'll review.
```

### Feature 02 — Bullhorn Note → Placement verify

```prompt
You are working on the Time Anomaly Agent project at /Users/jacksparrow/SANBOX_WORK/time-anomaly-agent.

Read CLAUDE.md, docs/v1-pilot-plan.md, then docs/plans/02-bullhorn-note-verify.md.

Execute that plan:
- Create branch feature/bh-note-verify from main
- Delegate to the gateway-builder sub-agent
- Write failing unit tests for the fallback path FIRST (the 2 tests in the plan)
- Write the verification script scripts/verify_bullhorn_note_association.py
- Update docs/bullhorn-api/README.md §6 item 3 with a placeholder "RESULT: pending live run"
- Run pytest -x; ruff check .
- Commit, print diff summary, STOP.

I will then run the script manually against the Bullhorn sandbox and paste the result back.
```

### Feature 03 — Phone E.164 normalization

```prompt
You are working on the Time Anomaly Agent project at /Users/jacksparrow/SANBOX_WORK/time-anomaly-agent.

Read CLAUDE.md, docs/v1-pilot-plan.md, then docs/plans/03-phone-normalization.md.

Execute the plan:
- Create branch feature/phone-normalization
- Delegate to test-writer first for the 12 test cases
- Then implement src/utils/phone.py
- Add phonenumbers to pyproject.toml
- pytest -x; ruff check .
- Commit, print diff summary, STOP.
```

### Feature 04 — Bullhorn → Postgres sync worker

```prompt
You are working on the Time Anomaly Agent project at /Users/jacksparrow/SANBOX_WORK/time-anomaly-agent.

Read CLAUDE.md, docs/v1-pilot-plan.md, then docs/plans/04-bullhorn-sync.md fully — this is the largest plan. Also read:
- docs/plans/01-schema-additions.md (must be merged to main before starting)
- docs/plans/03-phone-normalization.md (must be merged to main before starting)
- docs/bullhorn-api/README.md (Bullhorn API contract)

Confirm features 01 and 03 are merged. If not, STOP and tell me.

Execute the plan:
- Create branch feature/sync-worker from main
- Delegate to the new sync-builder sub-agent (see .claude/agents/sync-builder.md)
- Write the 16 tests FIRST (13 unit + 3 integration)
- Then implement src/worker/bullhorn_sync.py and src/worker/sync_models.py
- Add the tiny migration 012_tenants_active_lastsync.py for tenants.is_active and tenants.last_sync_at
- Add get_timesheet_entries to src/bullhorn/ats.py per the plan
- Patch send_sms node to handle NULL candidate_phone (escalate to HITL)
- pytest -x; ruff check .
- Update docs/v1-pilot-todos.md
- Commit, print diff summary, STOP.

This is the most important feature. Use high care and effort.
```

### Feature 05 — Scheduler

```prompt
You are working on the Time Anomaly Agent project at /Users/jacksparrow/SANBOX_WORK/time-anomaly-agent.

Read CLAUDE.md, docs/v1-pilot-plan.md, then docs/plans/05-scheduler.md.
Confirm feature 04 (sync worker) is merged. If not, STOP.

Execute the plan:
- Create branch feature/scheduler
- Write the 7 tests FIRST
- Then implement src/worker/scheduler.py
- Add apscheduler to pyproject.toml
- Add scheduler service to docker-compose.yml
- Smoke test: SCHEDULER_INTERVAL_HOURS=0.1 python -m src.worker.scheduler — runs ticks, graceful Ctrl-C
- pytest -x; ruff check .
- Update docs/v1-pilot-todos.md
- Commit, print diff summary, STOP.

After this lands and is merged: I will demo end-to-end against my Bullhorn sandbox before any AWS spend (per docs/v1-pilot-plan.md Step B exit criteria).
```

---

## Step C prompts (containerize, infra, deploy)

### Feature 06 — Containerize

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, docs/plans/06-containerize.md.

Confirm Step B (features 1-5) is fully merged and the local sandbox demo was successful. If not, STOP.

Execute the plan:
- Create branch feature/containerize
- Delegate to infra-architect sub-agent (.claude/agents/infra-architect.md)
- Add /health endpoint with the 3 tests
- Write Dockerfile and Dockerfile.worker (multi-stage, non-root user)
- Write .dockerignore
- Write docker-compose.prod.yml
- Verify: docker build, docker compose up, curl /health
- pytest -x; ruff check .
- Commit, print diff, STOP.
```

### Feature 07 — Terraform infrastructure

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, all 4 ADRs in docs/decisions/, and docs/plans/07-terraform-infra.md fully — this is large.

Execute the plan:
- Create branch feature/terraform-infra
- Delegate to infra-architect sub-agent
- Write all .tf files listed in the plan
- Write infra/README.md with bootstrap instructions
- Run terraform fmt -check, terraform validate, tflint
- DO NOT run terraform apply — that's done manually per Plan 12
- Commit, print diff, STOP.

Remember: do NOT actually create AWS resources from this branch. Only the .tf files.
```

### Feature 08 — AWS SES (replace Resend)

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, docs/decisions/002-ses-over-resend.md, docs/plans/08-aws-ses-integration.md.

Execute:
- Create branch feature/aws-ses
- Delegate to ses-builder sub-agent (.claude/agents/ses-builder.md)
- Write all 10 tests FIRST
- Implement src/email/ses_client.py with the same public signature as src/email/resend_client.py
- Implement src/email/bounce_handler.py
- Migration 013_email_bounce_columns.py (reversible)
- Update src/agent/nodes/send_recruiter_email.py to import ses_client
- Add POST /webhooks/ses-events route
- DELETE src/email/resend_client.py
- Verify: grep -ri "resend" src/ tests/ — only ADR mention should remain
- pytest -x; ruff check .
- Commit, print diff, STOP.
```

### Feature 09 — Redis token cache

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, docs/decisions/003-redis-from-day-one.md, docs/plans/09-redis-token-cache.md.

Execute:
- Create branch feature/redis-token-cache
- Delegate to gateway-builder sub-agent
- Write the 7 tests FIRST (use fakeredis)
- Implement src/cache/redis_client.py
- Refactor src/bullhorn/auth.py to use Redis (fallback to in-process if REDIS_URL unset)
- Add redis to pyproject.toml; add redis service to docker-compose.yml
- pytest -x; ruff check .
- Commit, print diff, STOP.
```

### Feature 10 — Sentry + CloudWatch

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, docs/plans/10-sentry-cloudwatch.md.

Execute:
- Create branch feature/sentry-cloudwatch
- Write the 6 tests FIRST
- Implement src/observability/{sentry,logging,metrics}.py
- Wire init into src/api/app.py and src/worker/scheduler.py
- Add metric emission to run_detectors, bullhorn_sync, send_sms, send_recruiter_email
- Replace logging.getLogger with structlog.get_logger across src/ (mass refactor)
- Add sentry-sdk[fastapi] and structlog to pyproject.toml
- Verify: no print() left in src/
- pytest -x; ruff check .
- Commit, print diff, STOP.
```

### Feature 11 — CI/CD

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, docs/plans/11-ci-cd-workflow.md.

Execute:
- Create branch feature/ci-cd
- Delegate to infra-architect sub-agent
- Write .github/workflows/ci.yml with 4 jobs: lint, test, terraform, web
- Write .github/workflows/deploy.yml (OIDC-based AWS auth)
- Write .github/CODEOWNERS, .github/pull_request_template.md, docs/runbooks/branch-protection.md
- Add CI badge to README.md
- Test locally with `act` if possible
- Commit, print diff, STOP.

I will manually configure GitHub branch protection in the GitHub UI per the runbook.
```

### Feature 12 — Deploy runbook

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, docs/plans/12-deploy-runbook.md.

Confirm features 06–11 are merged. If not, STOP.

Execute:
- Create branch feature/deploy-runbook
- Write the three runbook files in docs/runbooks/{deploy,rollback,operational}.md
- Write scripts/seed_secret.py and scripts/bootstrap_tenant.py (the latter is a stub used by Plan 13)
- Update README.md with runbook links
- Commit, print diff, STOP.

I will then walk through the deploy runbook manually against AWS.
```

### Feature 13 — Tenant onboarding

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, docs/plans/13-tenant-onboarding.md.

Confirm features 01-12 are merged AND production is deployed. If not, STOP.

Execute:
- Create branch feature/tenant-onboarding
- Delegate to gateway-builder sub-agent for OAuth helpers
- Write the 7 tests FIRST
- Flesh out scripts/bootstrap_tenant.py (was a stub from Plan 12)
- Implement src/api/onboarding.py with start + callback routes
- Add web/src/pages/OnboardingComplete.tsx
- Write docs/runbooks/onboard-new-tenant.md
- pytest -x; ruff check .
- Commit, print diff, STOP.
```

---

## Step D prompts (after team answers Group B)

### Feature 14 — Group B detector

```prompt
You are working on the Time Anomaly Agent project. Read CLAUDE.md, docs/v1-pilot-plan.md, docs/group-b-questions.md (which now has the team's answers), docs/plans/14-group-b-detector.md (which has been expanded with the locked spec).

Execute the plan as written.

Be especially careful that:
- The detector is idempotent (CLAUDE.md rule #6)
- It uses the exception_registry suppression pattern consistent with A1/A2/C
- All A1/A2/C tests still pass
- New B tests are comprehensive (table-driven, edge cases)

Commit, print diff, STOP.
```

---

## Universal "next-feature" prompt (fallback)

If you ever just want to advance one step without specifying which:

```prompt
You are working on the Time Anomaly Agent project. Read docs/v1-pilot-todos.md.

Find the next "pending" feature in the "Up next" section. Read its plan in docs/plans/.

Execute it per the standard workflow loop in docs/v1-pilot-plan.md §4.

Stop after committing locally — print diff summary, do not push.
```
