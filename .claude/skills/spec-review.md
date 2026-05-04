---
name: spec-review
description: Run a thorough pre-merge review on a feature branch using the code-reviewer sub-agent. Compares the diff against the feature's plan doc, checks every CLAUDE.md hard rule, verifies tests cover the spec, runs the full test suite. Reports BLOCKERS / WARNINGS / NITS or APPROVED.
---

# /spec-review

The discipline gate before merging any feature branch. Mirrors what a senior reviewer would check, mechanized.

## Usage

```
/spec-review [<plan-doc>]
```

If `<plan-doc>` not given, the skill infers it from the branch name (e.g. `feature/sync-worker` → `docs/plans/04-bullhorn-sync.md`).

## What it checks (in order)

1. **The diff exists.** `git diff main...HEAD` is non-empty.

2. **Plan alignment.** Every `Files touched` entry in the plan appears in the diff. Every `Acceptance criteria` checkbox is met. If the diff goes beyond the plan, flag as WARNING — scope creep.

3. **CLAUDE.md rule audit:**
   - **Rule 1 (multi-tenant):** any new business table has `tenant_id`, RLS policy, RLS test
   - **Rule 2 (TDD):** for every new function/node, look for a corresponding test added in the same diff
   - **Rule 3 (no fixtures in `src/`):** scan for hardcoded sample data outside `tests/fixtures/`
   - **Rule 4 (BH writes):** any new BH write call has `confirm_intent` predecessor and `verify_write` successor in graph topology
   - **Rule 5 (audit per node):** any new graph node calls `write_audit_event`
   - **Rule 6 (idempotency):** new detectors include an idempotency test
   - **Rule 7 (no secrets):** scan diff for likely secrets (regex: high-entropy strings, common patterns: `sk-`, `AKIA`, `xoxb-`, etc.)
   - **Rule 8 (no BTE automation):** scan for `playwright`, `selenium`, `bte.bullhornstaffing`, `mypeoplenet` in code (mentions in docs OK)

4. **Style:**
   - `ruff check .` clean
   - `ruff format --check .` clean
   - No `print()` in `src/`
   - Every public function has type hints
   - No `# TODO` without ticket reference / BRD section / spec doc reference

5. **Tests run green:**
   - `pytest -x` returns 0
   - Coverage of changed files is reasonable (subjective; flag if a new file has no tests)

6. **Migration discipline (if migrations present):**
   - Numbered correctly (no skip)
   - Has `downgrade()` that reverses `upgrade()`
   - `alembic upgrade head && downgrade -1 && upgrade head` works on a fresh DB
   - RLS policy in same migration as new tenant-scoped table

7. **Schema sanity (if `src/db/models.py` changed):**
   - SQLAlchemy model matches the migration column types exactly
   - `__table_args__` indexes mirror the migration

8. **`docs/v1-pilot-todos.md` updated:**
   - This feature's row moved to `Done` (or `in-progress` if not yet committed)
   - Date + commit SHA recorded

## Output format

The skill produces a structured report:

```
=== Spec Review: feature/<name> ===
Plan: docs/plans/<NN>-<name>.md

BLOCKERS (must fix before merge):
  - <file>:<line> — <description>
  - ...

WARNINGS (should fix; merge OK if user accepts):
  - <description>
  - ...

NITS (style / consistency, optional):
  - <description>

VERDICT: APPROVED | CHANGES_REQUESTED

If APPROVED, here is the suggested PR description:
---
<title>

## Summary
<bullets>

## Plan
docs/plans/<NN>-<name>.md

## Tests
<bullets>

## Acceptance criteria (from plan)
- [x] ...
---
```

## Sub-agent it delegates to

The skill drives the existing `code-reviewer` sub-agent (`.claude/agents/code-reviewer.md`) for the line-by-line review portion. The skill itself orchestrates the structural checks (plan alignment, file presence, test running).

## Things this skill refuses to do

- Auto-fix blockers — it reports; the user (or `/add-feature` re-run) fixes
- Approve a diff that has BLOCKERS
- Approve if `pytest -x` is red
- Approve if any CLAUDE.md hard rule is violated
- Skip the plan doc cross-check

## Pre-merge checklist this skill effectively automates

When you would normally write a PR comment that says "looks good, but please add a test for X and update the docs," `/spec-review` produces that comment for you — pre-merge, on the local branch, before you've even pushed.

## Related skills

- `/add-feature` — develop the feature.
- `/deploy` — ship it.
