# Plan 04 — Bullhorn → Postgres sync worker

**Branch:** `feature/sync-worker`
**Effort:** 2–3 days
**Depends on:** Plan 01 (schema), Plan 03 (phone normalization)
**Unblocks:** Plan 05 (scheduler), real data flowing end-to-end
**Sub-agent:** `sync-builder` (new), with `test-writer` for the TDD harness

## Goal

A per-tenant sync worker that, given a `tenant_id`, pulls placements + timesheets from that tenant's Bullhorn into our local Postgres cache, incrementally (only changed records since last watermark), idempotently, with full audit trail.

## Why now

This is the missing input layer. Without it, detectors have nothing to scan. Without detectors, no alerts. Without alerts, the agent never runs.

## Files touched

**New:**
- `src/worker/__init__.py` (already exists)
- `src/worker/bullhorn_sync.py`
- `src/worker/sync_models.py` — internal dataclasses for the sync result (counts, errors)
- `tests/unit/test_bullhorn_sync_unit.py` — pure logic with mocked httpx
- `tests/integration/test_bullhorn_sync_integration.py` — uses real Postgres, mocked Bullhorn

**Modified:**
- None of the existing graph nodes, detectors, or API code. Sync is a new top-level concern.

## Existing code to reuse

| Function | File | Role |
|---|---|---|
| `get_bh_session(tenant_id, db)` | `src/bullhorn/auth.py` | Returns `(BhRestToken, restUrl)` cached in Redis after Plan 09; in-process dict for now |
| `get_placement(placement_id, ..., db)` | `src/bullhorn/ats.py:112` | Single-record fetch — used for backfill |
| `get_placement_timesheets(placement_id, ..., db)` | `src/bullhorn/ats.py:198` | Per-placement timesheet fetch |
| `get_tenant_session(tenant_id)` | `src/db/session.py` | RLS-bound DB session |
| `write_audit_event(...)` | `src/agent/audit.py` | Writes one `agent_alert_events` row |
| `normalize_to_e164(...)` | `src/utils/phone.py` (Plan 03) | Phone normalization at write time |

## Algorithm

For one tenant:

```
1. Open get_tenant_session(tenant_id).
2. Read tenant.last_sync_at.  If never synced, default = (today - 90 days).
3. Get BhRestToken + restUrl via get_bh_session.
4. Fetch changed placements:
     GET /query/Placement
       ?where=dateLastModified>=<watermark> AND status<>'Archive'
       &fields=id,status,dateBegin,dateEnd,employmentType,
                payRate,billRate,overtimeRate,dateLastModified,
                candidate(id,firstName,lastName,phone,mobile,email),
                owner(id,firstName,lastName,email),
                clientCorporation(id,name)
       &start=0&count=200
       paginate via &start=N until no more results
5. For each placement:
     - Map BH fields → our placements columns (see schema in Plan 01)
     - Normalize candidate_phone via normalize_to_e164 (prefer mobile over phone)
     - UPSERT into placements (ON CONFLICT (tenant_id, bullhorn_id) DO UPDATE)
     - Set last_synced_at = now()
6. Fetch changed timesheets:
     GET /query/Timesheet
       ?where=dateLastModified>=<watermark>
       &fields=id,placement(id),candidate(id),clientCorporation(id),
                endDate,hoursWorked,timesheetEntryApprovalStatusLookup,
                processingStatus,dateLastModified,externalID
       &start=0&count=200
       paginate
7. For each timesheet:
     - Look up our placements.id by (tenant_id, bullhorn_id=placement.id)
     - If parent placement not in our cache: skip (will be covered next sweep)
     - UPSERT into timesheets (ON CONFLICT (tenant_id, bullhorn_id) DO UPDATE)
8. UPDATE tenants SET last_sync_at = now() WHERE id = tenant_id.
9. write_audit_event(
       alert_id=NULL,                    # not tied to an alert
       tenant_id=tenant_id,
       event_type='sync.completed',
       actor_type='sync_worker',
       metadata={
         'placements_upserted': P,
         'timesheets_upserted': T,
         'duration_ms': D,
         'watermark': old_watermark.isoformat(),
       },
   )
10. Return SyncResult(P, T, D, errors=[]).
```

Failure modes:
- **Bullhorn 401**: refresh token via existing `get_bh_session` retry logic; one retry max.
- **Bullhorn 429**: exponential backoff (1s, 2s, 4s, 8s, 16s); after 5 retries, raise `SyncError`. Tenant's sync skipped this cycle; will retry next.
- **Per-placement parse error**: log + audit `sync.row_failed` with `bullhorn_id`; continue with next row. One bad row does not fail the whole sync.
- **DB error**: bubble up; sync transaction aborts; no partial data.

## REG/OT detail (deferred to detector trigger time)

We do NOT fetch `TimesheetEntry` rows during sync. Reason: 1 timesheet → ~5–7 entry rows means 5–7× the API calls. Instead, when `C_REG` or `C_OT` detector runs and needs the breakdown, it fetches `TimesheetEntry` for that one timesheet on demand via a new helper `get_timesheet_entries(timesheet_id, ...)` in `src/bullhorn/ats.py` (added in this branch). Cached in Redis with 24h TTL. This is a deliberate trade-off: sync is fast, detector is slightly slower but only when it would fire.

`get_timesheet_entries` is added in this plan (small addition) but only *used* once C_REG / C_OT detectors actually trigger — the existing detector code already has the integration point.

## Tenant gating

- `tenants.is_active` (added in this branch via a tiny migration, OR inferred via `bullhorn_credentials` row presence — pick one). Decision: add `is_active BOOLEAN NOT NULL DEFAULT TRUE` to `tenants` so we can pause without deleting creds.
- Sync worker iterates only tenants where `is_active=TRUE` AND a `bullhorn_credentials` row exists.

## Tests

**Unit (pure, mocked httpx):**

1. `test_sync_first_run_uses_90_day_watermark`
2. `test_sync_subsequent_run_uses_last_sync_at_watermark`
3. `test_sync_paginates_when_more_than_200_placements`
4. `test_sync_skips_placement_with_status_archive` (server-side filter, but defense in depth)
5. `test_sync_normalizes_phone_via_normalize_to_e164` (mock the helper, assert called)
6. `test_sync_prefers_mobile_over_phone` (when both present)
7. `test_sync_upserts_existing_placement_changes_only_modified_fields`
8. `test_sync_skips_timesheet_when_parent_placement_not_cached`
9. `test_sync_writes_audit_event_on_completion` (assert `event_type='sync.completed'`)
10. `test_sync_continues_after_per_row_parse_error` (one bad row → others still inserted, audit row of type `sync.row_failed`)
11. `test_sync_retries_429_with_backoff` (assert sleep called with [1,2,4,8,16])
12. `test_sync_raises_after_5_failed_retries`
13. `test_sync_inactive_tenant_is_skipped`

**Integration (real Postgres, mocked Bullhorn responses):**

14. `test_sync_end_to_end_inserts_placements_and_timesheets` — seed empty tenant, run sync against canned BH responses, assert N rows in each table with the right tenant_id under RLS.
15. `test_sync_idempotent_on_rerun` — run twice, assert row count unchanged, `updated_at` advanced.
16. `test_sync_cross_tenant_isolation` — run sync for tenant A, query as tenant B with `SET LOCAL app.tenant_id = B`, assert zero rows.

## Acceptance criteria

- [ ] All 16 tests green
- [ ] Existing 616+ tests still green
- [ ] Tiny migration `012_tenants_active_lastsync.py` adds `tenants.is_active` and `tenants.last_sync_at`; reversible
- [ ] `ruff check .` clean
- [ ] Type hints on every public function
- [ ] No `print()`; uses `structlog`
- [ ] Manual run against Raviteja's Bullhorn sandbox: pulls real data successfully, populates ~10+ placements

## Verification

```bash
# Unit + integration
pytest -x tests/unit/test_bullhorn_sync_unit.py
pytest -x tests/integration/test_bullhorn_sync_integration.py

# Live (against sandbox, after seeding a tenant + bullhorn_credentials row)
ENVIRONMENT=sandbox python -m src.worker.bullhorn_sync --tenant-slug demo

# Inspect what landed
docker exec -it time-anomaly-agent-postgres-1 psql -U taa -d time_anomaly -c \
  "SELECT bullhorn_id, candidate_name, candidate_phone, employment_type, last_synced_at
   FROM placements WHERE tenant_id = (SELECT id FROM tenants WHERE slug='demo');"
```

## Out of scope

- Multi-region sync (one region for v1)
- Concurrent multi-tenant sync (Plan 05 / scheduler runs them serially per tick; for >50 tenants we'll add concurrency)
- Webhook-driven sync (Bullhorn doesn't offer ATS-side webhooks anyway; we poll)
- Backfill of historical data > 90 days (set the initial watermark earlier manually if a tenant requests it)

## Risks

- **Risk:** Bullhorn rate limits vary by customer plan, undocumented for sandbox.
  **Mitigation:** exponential backoff + concurrency=1 per tenant. CloudWatch alarm on `429` rate during pilot.
- **Risk:** A placement's candidate has no phone or email at all.
  **Mitigation:** stored as NULL; downstream `send_sms` checks and routes to HITL with reason="no_contact_info" (handled in Plan 04 by the existing `send_sms` node which we'll patch — small change, called out in acceptance criteria).
- **Risk:** Sync is slow on first run for a large tenant (10k+ placements).
  **Mitigation:** initial watermark default 90 days bounds the first fetch. For tenants needing deeper backfill, run a one-shot script with custom watermark.
