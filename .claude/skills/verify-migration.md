---
name: verify-migration
description: Prove the latest migration is reversible by running upgrade -> downgrade -> upgrade.
---

# /verify-migration

Verifies that the latest Alembic migration is fully reversible. Runs `alembic upgrade head`, then `downgrade -1`, then `upgrade head` again. If any step fails or the schema doesn't match between the two upgrades, reports the issue.

## Usage

```
/verify-migration
```

## Steps

1. Confirm the database is up: `docker compose ps postgres` should show healthy. If not, suggest running `/db-up` first and stop.
2. Capture current schema fingerprint: `pg_dump --schema-only` of the target DB, hash it.
3. Run `alembic upgrade head`. Fail loudly if errors.
4. Run `alembic downgrade -1`. Fail loudly if errors.
5. Run `alembic upgrade head` again.
6. Capture the new fingerprint and compare to the original. They must match.
7. Report:
   - ✅ If both upgrades produced identical schema and no errors: "Migration is reversible."
   - ❌ Otherwise: print the failing alembic output and the schema diff.

## Acceptance

- Three alembic commands all exit 0
- Schema fingerprint after the second upgrade matches the original
- The migration file is safe to commit
