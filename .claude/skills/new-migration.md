---
name: new-migration
description: Scaffold a new Alembic migration with sequential numbering and RLS template if tenant-scoped.
---

# /new-migration

Creates a new Alembic migration in `migrations/versions/` following project conventions. Delegates the actual schema design to the `schema-architect` sub-agent.

## Usage

```
/new-migration <description> [--tenant-scoped]
```

Examples:
- `/new-migration create agent_alerts table --tenant-scoped`
- `/new-migration add severity column to agent_alerts`

## Steps

1. Look at `migrations/versions/` and find the highest existing migration number. Next number = `format(N+1, "03d")`.
2. Run `alembic revision -m "<description>"` to generate the file template.
3. Rename the generated file to prefix it with the sequential number (e.g. `003_create_agent_alerts.py`).
4. Invoke the `schema-architect` sub-agent with the description and `--tenant-scoped` flag if given. The sub-agent fills in:
   - `upgrade()` and `downgrade()` bodies
   - For tenant-scoped tables: `tenant_id`, RLS policy, ENABLE/FORCE ROW LEVEL SECURITY, indexes
   - Append-only triggers if the table requires it
5. Verify the migration file matches CLAUDE.md hard rules.
6. Remind the user to add an RLS isolation test in `tests/integration/test_rls.py` if tenant-scoped.

## Acceptance

- New file at `migrations/versions/<NNN>_<description>.py`
- File contains both `upgrade()` and `downgrade()` with real bodies
- If tenant-scoped: file contains `tenant_id`, `CREATE POLICY tenant_isolation`, `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`
- The user is reminded to write the RLS isolation test
