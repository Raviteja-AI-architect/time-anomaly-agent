# Plan 01 — Schema additions for sync

**Branch:** `feature/schema-sync-cols`
**Effort:** 0.5 day
**Depends on:** none
**Unblocks:** 02 (note verify is independent), 03 (phone normalization), 04 (sync worker)
**Sub-agent:** `schema-architect`

## Goal

Add the columns the sync worker needs to populate, on `placements` and `timesheets`, in one reversible Alembic migration `011_sync_columns.py`. RLS untouched.

## Why now

Sync worker (Plan 04) cannot be implemented without these columns. Doing it as a separate first migration makes the diff small, reviewable, and reversible if we change our minds.

## Files touched

**New:**
- `migrations/versions/011_sync_columns.py`
- `tests/integration/test_011_sync_columns.py` — RLS isolation test for the new columns

**Modified:**
- `src/db/models.py` — extend `Placement` and `Timesheet` SQLAlchemy models with the new fields

**Untouched:**
- All `src/agent/`, `src/api/`, `src/sms/`, `src/email/`, `src/worker/` — no business-logic code changes in this branch.

## Existing code to reuse

- Migration template from `migrations/versions/002_create_placements_timesheets.py`
- `_enable_rls(...)` helper (already in migrations conftest)
- RLS test pattern from `tests/integration/test_rls.py`
- `Placement` / `Timesheet` model classes in `src/db/models.py`

## Schema changes — exact column list

### Add to `placements`

| Column | Type | Null | Default | Why |
|---|---|---|---|---|
| `candidate_phone` | TEXT | YES | NULL | Where to send SMS. Populated from `placement.candidate.phone` or `.mobile` (sync prefers `mobile` if both present). E.164 normalized. |
| `candidate_email` | TEXT | YES | NULL | Future use; from `placement.candidate.email`. |
| `candidate_bullhorn_id` | BIGINT | YES | NULL | From `placement.candidate.id`. |
| `recruiter_email` | TEXT | YES | NULL | From `placement.owner.email` — used by `send_recruiter_email`. |
| `recruiter_name` | TEXT | YES | NULL | From `placement.owner.firstName + lastName`. Used in email greeting. |
| `recruiter_bullhorn_id` | BIGINT | YES | NULL | From `placement.owner.id` — for Note `personReference`. |
| `client_bullhorn_id` | BIGINT | YES | NULL | From `placement.clientCorporation.id`. |
| `expected_weekly_hours` | NUMERIC(8,2) | YES | NULL | Drives C_VARIANCE detector. Default behavior if NULL: variance check skipped. |
| `employment_type` | TEXT | YES | NULL | `W2` / `1099` / etc. Drives C_REG, C_OT gating. |
| `last_bullhorn_modified_at` | TIMESTAMPTZ | YES | NULL | `placement.dateLastModified` — sync watermark for incremental fetch. |
| `last_synced_at` | TIMESTAMPTZ | YES | NULL | When *we* last successfully ingested this row. |

### Add to `timesheets`

| Column | Type | Null | Default | Why |
|---|---|---|---|---|
| `processing_status` | TEXT | YES | NULL | Bullhorn `Timesheet.processingStatus` — separate from approval status. |
| `last_bullhorn_modified_at` | TIMESTAMPTZ | YES | NULL | `timesheet.dateLastModified` — incremental sync. |
| `bte_external_id` | TEXT | YES | NULL | `timesheet.externalID` — needed for BTE deeplink construction. |

### Indexes

```sql
CREATE INDEX idx_placements_tenant_last_modified
  ON placements (tenant_id, last_bullhorn_modified_at);
CREATE INDEX idx_timesheets_tenant_last_modified
  ON timesheets (tenant_id, last_bullhorn_modified_at);
```

These power the incremental sync `WHERE last_bullhorn_modified_at > <watermark>` queries.

## Tests

**Failing tests written FIRST (TDD rule).**

1. `test_011_upgrade_adds_placement_columns` — apply migration, query `information_schema.columns`, assert each new column is present with expected type.
2. `test_011_upgrade_adds_timesheet_columns` — same.
3. `test_011_downgrade_removes_columns` — `alembic downgrade -1`, assert columns gone.
4. `test_011_indexes_exist` — assert the two new indexes are present after upgrade.
5. `test_011_rls_isolation_still_holds_placements` — extend the existing RLS test to cover one of the new columns; tenant A cannot SELECT tenant B's `candidate_phone`.
6. `test_011_rls_isolation_still_holds_timesheets` — same.

## Acceptance criteria

- [ ] `alembic upgrade head` clean
- [ ] `alembic downgrade -1 && alembic upgrade head` clean (reversible)
- [ ] `alembic check` shows no drift between models and DB
- [ ] All 6 new tests pass
- [ ] Existing 616 tests still pass
- [ ] `ruff check .` clean

## Verification

```bash
# in feature/schema-sync-cols branch
alembic upgrade head
alembic downgrade -1
alembic upgrade head
alembic check
pytest -x tests/integration/test_011_sync_columns.py
pytest -x  # full suite
ruff check .
```

## Out of scope

- Populating the columns (that's Plan 04, the sync worker)
- Bullhorn API client changes (already returns the fields we need)
- Modeling `candidates` / `bullhorn_users` as proper tables — denormalized into `placements` for v1 (see ADR backlog item)

## Risks

- **Risk:** existing rows in `placements` / `timesheets` have NULL for new columns; detector/SMS code assumes non-NULL.
  **Mitigation:** all callers (e.g. `send_sms`) must defensively handle NULL `candidate_phone` — either skip alert or escalate to HITL with reason "missing phone." Add this to Plan 04's acceptance criteria.

- **Risk:** Adding columns to a hot table on a large prod DB can lock briefly.
  **Mitigation:** at pilot scale tables are tiny. For future scale, use `ALTER TABLE ... ADD COLUMN ... NULL` (no default fill) which is metadata-only in Postgres 11+.
