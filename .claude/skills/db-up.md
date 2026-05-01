---
name: db-up
description: Bring up the local stack idempotently — postgres + localstack + migrations + seed data.
---

# /db-up

Brings up the local development environment. Idempotent — safe to run multiple times.

## Usage

```
/db-up
```

## Steps

1. From repo root, run `docker compose up -d`.
2. Poll `docker compose ps` until the postgres service shows healthy (timeout 60s). If it doesn't go healthy, dump the logs with `docker compose logs postgres` and stop.
3. Run `alembic upgrade head`. If migrations fail, print the error and stop — do not proceed to seed.
4. If `scripts/seed_demo.py` exists, run `python scripts/seed_demo.py`. The seed script must be idempotent (use ON CONFLICT or check-before-insert).
5. Print a one-line summary:
   - Postgres: ✅ healthy on localhost:5432
   - LocalStack: ✅ on localhost:4566
   - Migrations: ✅ at head (`alembic current`)
   - Demo data: ✅ seeded (or "ℹ no seed script yet" before Phase 1 lands)

## Acceptance

- `docker compose ps` shows postgres healthy and localstack running
- `alembic current` returns the latest migration revision
- The user can connect: `psql postgresql://taa:taa@localhost:5432/time_anomaly -c '\dt'` returns the expected tables
