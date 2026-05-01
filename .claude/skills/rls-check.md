---
name: rls-check
description: Run the RLS cross-tenant isolation suite — security-critical gate before merging schema changes.
---

# /rls-check

Runs the RLS isolation tests in `tests/integration/test_rls.py`. These tests prove that a query as tenant A cannot see tenant B's rows in any tenant-scoped table. **Run this before every schema change merge.**

## Usage

```
/rls-check
```

## Steps

1. Confirm postgres is up. If not, suggest `/db-up` and stop.
2. Confirm the test DB exists and migrations are at head.
3. Run: `pytest tests/integration/test_rls.py -x -ra --tb=long`
4. The test suite must include — at minimum — one test per multi-tenant table that:
   - Inserts a row as tenant A
   - Switches to tenant B's session (`SET LOCAL app.tenant_id = '<B>'`)
   - Asserts tenant B sees zero rows for that table
5. Report:
   - ✅ "RLS verified for N tables: <list>"
   - ❌ Print the failing table name and the leaked row(s). Treat this as a P0 — no schema changes ship until fixed.

## Acceptance

- All RLS tests pass
- Every multi-tenant table in `src/db/models.py` has at least one test in this suite
- If a multi-tenant table exists without a corresponding RLS test, the skill reports it as a coverage gap

## Why this is a separate skill

RLS bugs are silent and catastrophic — tenant data leaks. Worth a dedicated keystroke so it's run frequently and never skipped.
