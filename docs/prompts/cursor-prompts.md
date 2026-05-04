# Cursor prompts — copy/paste, one per feature

Cursor reads `.cursor/rules/*.mdc` automatically — those rules are always-on for this project. The prompts below are minimal because the rules carry the project context.

If you're using Cursor's **Composer** (Cmd+I) or **Agent mode** to drive a whole feature, paste the full prompt. If you're just iterating in the editor with **Inline Edit** (Cmd+K), use snippets from a prompt rather than the whole thing.

---

## How to use

1. Open Cursor in the project root.
2. Cmd+I to open Composer.
3. Pick the feature you want; copy/paste the prompt block.
4. Cursor will reference the plan doc, write failing tests first, then code.
5. Review diff in Cursor's diff view. Approve hunk-by-hunk.
6. Commit + push when satisfied.

---

## Step B prompts

### Feature 01 — Schema additions

```prompt
Implement docs/plans/01-schema-additions.md exactly.

Branch: feature/schema-sync-cols (create from main).

Order:
1. Write the 6 failing tests in tests/integration/test_011_sync_columns.py
2. Run them — confirm they fail.
3. Write migration migrations/versions/011_sync_columns.py.
4. Update src/db/models.py to match.
5. Run alembic upgrade head, alembic downgrade -1, alembic upgrade head.
6. Run pytest -x and ruff check.
7. Update docs/v1-pilot-todos.md.

Stop after committing. Do not push. Show me the diff.
```

### Feature 02 — Bullhorn Note → Placement verify

```prompt
Implement docs/plans/02-bullhorn-note-verify.md.

Branch: feature/bh-note-verify.

Write the 2 failing unit tests first, then the script scripts/verify_bullhorn_note_association.py, then update docs/bullhorn-api/README.md.

Do not run the live script — I'll do that against the sandbox.
```

### Feature 03 — Phone normalization

```prompt
Implement docs/plans/03-phone-normalization.md.

Branch: feature/phone-normalization.

12 failing tests first (table-driven), then src/utils/phone.py. Add phonenumbers to pyproject.toml.
```

### Feature 04 — Sync worker

```prompt
Implement docs/plans/04-bullhorn-sync.md exactly. This is the largest feature.

Branch: feature/sync-worker.

Confirm features 01 and 03 are merged to main first.

Order strictly:
1. The 16 failing tests (13 unit + 3 integration).
2. Migration 012_tenants_active_lastsync.py.
3. src/worker/sync_models.py (small dataclasses).
4. src/worker/bullhorn_sync.py (the sync function).
5. Add get_timesheet_entries() to src/bullhorn/ats.py.
6. Patch src/agent/nodes/send_sms.py to escalate to HITL when candidate_phone is NULL.

Run pytest -x. Run ruff check. Update docs/v1-pilot-todos.md.

Use the .claude/agents/sync-builder.md sub-agent's persona.

High care, high effort. This is the foundation for everything.
```

### Feature 05 — Scheduler

```prompt
Implement docs/plans/05-scheduler.md.

Branch: feature/scheduler.

Confirm feature 04 merged.

7 failing tests first. Then src/worker/scheduler.py using APScheduler. Add apscheduler to pyproject.toml. Add scheduler service to docker-compose.yml.

Smoke run with SCHEDULER_INTERVAL_HOURS=0.1 to confirm ticks fire.
```

---

## Step C prompts (after Step B demo)

### Feature 06 — Containerize

```prompt
Implement docs/plans/06-containerize.md.

Branch: feature/containerize.

Order:
1. /health endpoint with 3 tests (test first).
2. Dockerfile (multi-stage, non-root, image <250 MB).
3. Dockerfile.worker (same builder, different CMD).
4. .dockerignore.
5. docker-compose.prod.yml.

Verify with docker build + curl /health.
```

### Feature 07 — Terraform

```prompt
Implement docs/plans/07-terraform-infra.md.

Branch: feature/terraform-infra.

Write all .tf files listed in the plan + infra/README.md.

Run terraform fmt -check, terraform validate, tflint.

DO NOT run terraform apply — only files. Apply is manual per Plan 12.
```

### Feature 08 — AWS SES

```prompt
Implement docs/plans/08-aws-ses-integration.md.

Branch: feature/aws-ses.

10 tests first. Then ses_client.py and bounce_handler.py. Migration 013. Replace Resend completely (delete src/email/resend_client.py).

After: grep -ri "resend" src/ tests/ should return zero hits in code (only ADR 002 in docs).
```

### Feature 09 — Redis cache

```prompt
Implement docs/plans/09-redis-token-cache.md.

Branch: feature/redis-token-cache.

7 tests first (fakeredis). Then src/cache/redis_client.py. Refactor src/bullhorn/auth.py to use it. Add redis service to docker-compose.yml.
```

### Feature 10 — Sentry + CloudWatch

```prompt
Implement docs/plans/10-sentry-cloudwatch.md.

Branch: feature/sentry-cloudwatch.

6 tests first. Then src/observability/{sentry,logging,metrics}.py. Wire init in API + worker startup. Replace logging.getLogger with structlog.get_logger across src/.

Add metric emission per the plan's table.
```

### Feature 11 — CI/CD

```prompt
Implement docs/plans/11-ci-cd-workflow.md.

Branch: feature/ci-cd.

Write .github/workflows/{ci,deploy}.yml + CODEOWNERS + PR template + branch-protection runbook.

Use OIDC for AWS auth — no static keys in GitHub Secrets.
```

### Feature 12 — Deploy runbook

```prompt
Implement docs/plans/12-deploy-runbook.md.

Branch: feature/deploy-runbook.

Write three runbooks: deploy.md, rollback.md, operational.md. Plus scripts/seed_secret.py and scripts/bootstrap_tenant.py (stub — Plan 13 fleshes the latter out).

I will execute the deploy runbook manually after merge.
```

### Feature 13 — Tenant onboarding

```prompt
Implement docs/plans/13-tenant-onboarding.md.

Branch: feature/tenant-onboarding.

7 tests first. Then OAuth start + callback routes in src/api/onboarding.py. Flesh out scripts/bootstrap_tenant.py. OnboardingComplete.tsx in web/. Write the operator runbook.
```

---

## Step D prompts

### Feature 14 — Group B detector (after team answers)

```prompt
Implement docs/plans/14-group-b-detector.md (now expanded with team-locked spec).

Branch: feature/group-b-detector.

Write comprehensive table-driven tests first based on the spec. Then implement src/agent/detectors/b.py.

Confirm A1/A2/C tests still pass after change.
```

---

## Tips for Cursor specifically

- **`.cursor/rules/40-no-go-zones.mdc` is always-on** — Cursor will refuse to write `print()` calls or hard-code secrets even if the prompt accidentally requests it. Trust the rules.
- For mass refactors (like the structlog swap in Feature 10), use **Composer with file scoping**: drag the relevant files into the prompt context so Cursor sees them all.
- For migration work, after writing the migration: open a terminal in Cursor and run `alembic upgrade head` to validate before committing.
- Use Cmd+L (chat) for "explain this" questions; Cmd+I (composer) for multi-file changes; Cmd+K (inline) for single-spot edits.

---

## When to use Claude Code vs Cursor

| Situation | Tool |
|---|---|
| Multi-file feature with planned spec | Either — Claude Code if you want it to drive the whole loop including running tests; Cursor if you want hunk-by-hunk control |
| Quick one-file fix or rename | Cursor inline |
| Architecture question / "explain this code" | Either chat |
| Big migration with many files | Claude Code (it handles long contexts better than Cursor for this) |
| Working on the React dashboard (`web/`) | Cursor (better TS/React tooling) |
| Working on Terraform | Either; Cursor inline is faster for tweaks |

Both tools share the same `.cursor/rules/*.mdc` (Cursor enforces them) and `CLAUDE.md` (Claude Code enforces them). The plans + ADRs + prompts in `docs/` are the shared source of truth.
