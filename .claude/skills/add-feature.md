---
name: add-feature
description: Drive the v1-pilot workflow loop for one feature. Reads the feature plan from docs/plans/NN-*.md, creates the branch, writes failing tests first, implements, runs the suite, updates the TODO tracker, commits, and stops before pushing.
---

# /add-feature

The standard workflow loop wrapped as a single command. Use this every time you start work on a new feature in the v1 pilot plan.

## Usage

```
/add-feature <plan-doc>
```

Examples:
```
/add-feature docs/plans/01-schema-additions.md
/add-feature docs/plans/04-bullhorn-sync.md
```

## What this skill does

1. **Read the inputs**, in order:
   - `CLAUDE.md` — hard project rules
   - `docs/v1-pilot-plan.md` — workflow loop, locked decisions
   - `docs/v1-pilot-todos.md` — confirm prerequisite features are `done`; if not, STOP
   - The plan doc passed as argument
   - Any ADRs the plan references

2. **Verify prerequisites:**
   - On `main` branch with clean working tree
   - All listed `Depends on:` features in the plan are merged to `main`
   - If a depended-on plan is not yet merged, STOP and report which one

3. **Create the feature branch:**
   ```bash
   git checkout main && git pull
   git checkout -b feature/<short-name-from-plan>
   ```

4. **Identify the right sub-agent** from the plan's `Sub-agent:` field. Delegate the implementation work to that agent. Common mappings:
   - schema → `schema-architect`
   - sync → `sync-builder`
   - bullhorn gateway → `gateway-builder`
   - graph node → `nodes-builder`
   - detector → `detector-builder`
   - email/SES → `ses-builder`
   - infra/Terraform/Docker → `infra-architect`
   - tests-only step → `test-writer`

5. **Drive the TDD cycle:**
   - Write the failing tests listed in the plan (every test enumerated in the plan's `Tests` section)
   - Run them — confirm they fail
   - Implement the code
   - Run them — confirm they pass
   - Run the FULL suite: `pytest -x`
   - Run `ruff check .`
   - If schema touched: `alembic upgrade head && alembic downgrade -1 && alembic upgrade head`

6. **Update the tracker:**
   - Edit `docs/v1-pilot-todos.md`: move the feature row to `Done` with date + commit SHA placeholder
   - If the plan needed amendments based on what you learned: edit the plan doc to reflect what was actually done

7. **Commit:**
   ```bash
   git add -A
   git commit -m "<concise-imperative-summary>

   Per docs/plans/NN-<feature>.md.
   - bullet-list of what changed
   - test coverage added
   "
   ```

8. **Stop here.** Do not push, do not open a PR. Show the user the commit SHA, the diff summary, and the suggested PR title. Wait for user approval before pushing.

## Acceptance criteria for this skill itself

- The branch name matches the `Branch:` field in the plan exactly
- The failing test was written and seen failing before the implementation
- All acceptance criteria checkboxes from the plan are satisfied
- `pytest -x` is green
- `ruff check .` is clean
- `docs/v1-pilot-todos.md` reflects the new state
- One logical commit (squash later if needed via PR)

## Things this skill must refuse to do

- Skip the failing-test-first step (CLAUDE.md rule #2)
- Push to remote without explicit user permission
- Open a PR without explicit user permission
- Force-push or amend commits already on the remote
- Disable a hook (`--no-verify`)
- Modify `main` directly
- Take an action that goes against `.cursor/rules/40-no-go-zones.mdc`

## When the plan is incomplete

If the plan doc has gaps (e.g. `Tests` section is vague, `Schema changes` missing types), STOP and ask the user to refine the plan first. Do not improvise on critical specs.

## Related skills

- `/spec-review` — runs the code-reviewer sub-agent over a feature branch before merge.
- `/deploy` — invoked separately, for Step C deployment work.
