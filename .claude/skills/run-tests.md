---
name: run-tests
description: Run pytest with project conventions — fail-fast, structured output, optional suite target.
---

# /run-tests

Runs the project's test suite with consistent flags. Fails fast on the first error so you see the real failure first.

## Usage

```
/run-tests              # all tests
/run-tests unit         # tests/unit/ only
/run-tests integration  # tests/integration/ only
/run-tests rls          # RLS isolation suite only
/run-tests <path>       # specific file or directory
```

## Steps

1. Determine target:
   - no arg → `tests/`
   - `unit` → `tests/unit/`
   - `integration` → `tests/integration/` (verifies postgres is up first; if not, suggest `/db-up` and stop)
   - `rls` → `tests/integration/test_rls.py`
   - any other arg → treat as a path
2. Run: `pytest <target> -x -ra --tb=short`
   - `-x` fail fast
   - `-ra` show short summary of skips/failures at the end
   - `--tb=short` compact tracebacks
3. If integration tests are involved, ensure `DATABASE_URL` points to a test DB (suffix `_test`) — never run integration tests against the dev DB.
4. Report:
   - ✅ "All N tests passed in Xs"
   - ❌ Show the first failing test's name, file:line, and the assertion that broke. Suggest the most likely fix based on common patterns (missing fixture, missing migration, missing env var).

## Acceptance

- pytest exit code 0
- No tests skipped without an explicit reason
- Output is short enough to scan in a few seconds
