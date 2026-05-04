# Plan 05 — Scheduler (APScheduler in-process)

**Branch:** `feature/scheduler`
**Effort:** 1 day
**Depends on:** Plan 04 (sync worker)
**Unblocks:** end-to-end live demo against Raviteja's Bullhorn sandbox
**Sub-agent:** `nodes-builder` (closest fit; or generalist + test-writer)

## Goal

A long-running worker process `src/worker/scheduler.py` that:
- Every 4 hours, for each `tenants.is_active = TRUE` tenant: run sync, then run detector sweep.
- Logs structured events for each tick.
- Graceful shutdown on SIGTERM.
- One process for v1 — single replica acceptable since work is bounded.

## Why now

Sync alone doesn't fire alerts. The detector sweep needs to be invoked after each sync. Without a scheduler, we'd have to run sync manually every 4 hours forever.

## Files touched

**New:**
- `src/worker/scheduler.py`
- `tests/unit/test_scheduler.py`
- `tests/integration/test_scheduler_integration.py`

**Modified:**
- `pyproject.toml` (or `requirements.txt`) — add `apscheduler>=3.10`
- `docker-compose.yml` — add a `scheduler` service (Step C will containerize properly)

## Existing code to reuse

| Function | File | Role |
|---|---|---|
| `sync_tenant(tenant_id)` | `src/worker/bullhorn_sync.py` (Plan 04) | The sync entry point per tenant |
| `run_detectors_for_tenant(tenant_id)` | New helper to wrap existing `run_detectors` node | Iterates active placements + current pay periods, calls each detector's `evaluate` |
| `get_platform_session()` | `src/db/session.py` | To list active tenants (no RLS, platform query) |
| `write_audit_event(...)` | `src/agent/audit.py` | Per-tick audit row (`scheduler.tick_completed`, `scheduler.tick_failed`) |

## Algorithm

```
on startup:
  configure structlog
  build APScheduler (AsyncIOScheduler)
  schedule one job per cron expression:
      sync_and_detect_all_tenants  every 4 hours, jitter ±5 min
  also schedule:
      health_heartbeat              every 60 seconds  (writes a row to redis health key)
  start scheduler
  install signal handlers for SIGINT, SIGTERM → graceful shutdown

sync_and_detect_all_tenants():
  start_ts = now()
  tenants = SELECT id, slug FROM tenants WHERE is_active = TRUE
  for tenant in tenants (serial):
    try:
      sync_result = await sync_tenant(tenant.id)
      detector_result = await run_detectors_for_tenant(tenant.id)
    except Exception as e:
      structlog.exception(...)
      write_audit_event(tenant_id=tenant.id, event_type='scheduler.tenant_failed', metadata={...})
      sentry_sdk.capture_exception(e)
      # continue — one tenant's failure doesn't block the others
  write_audit_event(tenant_id=None, event_type='scheduler.tick_completed', metadata={
    'tenants_processed': len(tenants),
    'duration_ms': elapsed_ms(start_ts),
  })

graceful shutdown:
  log 'shutdown received'
  scheduler.shutdown(wait=True)  # let in-flight jobs finish
  exit 0
```

## Cron expression

Configurable via env var `SCHEDULER_INTERVAL_HOURS` (default `4`). Acceptable values: 1–24. Jitter ±5 minutes prevents synchronized sync storms across replicas (we'll have one replica in v1, but it's free to add).

## Tests

**Unit:**

1. `test_scheduler_processes_only_active_tenants`
2. `test_scheduler_continues_when_one_tenant_fails`
3. `test_scheduler_writes_tick_completed_audit_with_counts`
4. `test_scheduler_writes_tenant_failed_audit_on_exception`
5. `test_scheduler_signals_sentry_on_exception`
6. `test_scheduler_graceful_shutdown_waits_for_inflight_job`

**Integration (real Postgres, mocked Bullhorn):**

7. `test_scheduler_full_tick_seeds_alerts_in_active_tenant` — seed two tenants (one active, one inactive), one mock Bullhorn returning data with a missing timesheet, run one tick, assert the active tenant has an `agent_alerts` row of type A1, the inactive tenant has none.

## Acceptance criteria

- [ ] All 7 tests green
- [ ] `python -m src.worker.scheduler` runs cleanly, logs every 60s heartbeat
- [ ] Pressing Ctrl-C: prints "shutdown received," exits with 0 within 5s if no in-flight work
- [ ] Existing tests still green
- [ ] Manual smoke: against Raviteja's sandbox + a seeded tenant, observe one full sync→detect cycle, alerts in dashboard

## Verification

```bash
# Run locally for 10 minutes; watch for 1 immediate-startup tick + heartbeats
SCHEDULER_INTERVAL_HOURS=0.1 python -m src.worker.scheduler

# In another terminal, seed a missing timesheet, watch alerts appear
docker exec -it time-anomaly-agent-postgres-1 psql -U taa -d time_anomaly -c \
  "SELECT alert_type, severity, state, created_at FROM agent_alerts ORDER BY created_at DESC LIMIT 5;"
```

## Out of scope

- Multi-replica scheduler (would need leader election or queue-driven). v1 is single replica; if it dies we lose at most one tick.
- Per-tenant cron overrides (some agencies want hourly, some daily). v1.1 will add `tenants.sync_cron` column.
- Real-time triggers (e.g. webhook from Bullhorn). Bullhorn ATS doesn't offer webhooks anyway.
- The Twilio inbound webhook handler (already exists in API; sync is independent).

## Risks

- **Risk:** APScheduler in-process means a crashed scheduler stops all sync.
  **Mitigation:** ECS Fargate auto-restarts the task on exit. CloudWatch alarm on `scheduler.tick_completed` audit rows older than 5h triggers if scheduler dies. Acceptable for v1 — RPO is "next tick," ~4h max.
- **Risk:** A long-running tenant blocks the next tick.
  **Mitigation:** per-tenant timeout 10 minutes (configurable). After that, log + Sentry + move on.
- **Risk:** Memory leak in long-running process.
  **Mitigation:** ECS task restart-on-OOM; weekly recycle (`task definition` updated forces redeploy in CI/CD). Not a concern at pilot scale.
