---
name: db-reset
description: Nuke the postgres volume and rebuild from scratch — destructive, asks confirmation.
---

# /db-reset

Destroys the local Postgres volume, recreates it, runs all migrations, and re-seeds. **Destructive.** Always asks for confirmation before nuking.

## Usage

```
/db-reset
```

## Steps

1. Show the user what will be destroyed:
   - Volume: `taa_pgdata` (all local DB state will be lost)
   - Container: postgres
2. Ask the user explicitly: "Type `nuke` to confirm." Wait for that exact response. If anything else, abort.
3. `docker compose down -v` — removes volumes
4. `docker compose up -d postgres` — recreate
5. Wait for postgres healthy (poll up to 60s)
6. `alembic upgrade head`
7. `python scripts/seed_demo.py` if it exists
8. Print summary: "DB reset complete. Migrations at <revision>. Seeded N tenants / M alerts."

## Acceptance

- Old volume gone, new volume created
- All migrations applied
- Seed data fresh
- User has explicitly confirmed before destruction

## Safety

- Never auto-runs in CI
- Refuses to run if `.env` ENVIRONMENT is not `local`
- Asks for `nuke` confirmation every time, no flag to skip it
