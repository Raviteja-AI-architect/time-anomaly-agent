# Plan 10 — Sentry + CloudWatch observability

**Branch:** `feature/sentry-cloudwatch`
**Effort:** 0.5 day
**Depends on:** Plan 07 (CloudWatch log groups exist)
**Unblocks:** confidence to deploy
**Sub-agent:** generalist + `code-reviewer` for the cross-cutting diff

## Goal

Wire Sentry into both the API and the worker. Configure structlog to emit JSON to stdout (CloudWatch Logs picks it up). Add custom CloudWatch metrics for the things that aren't free out-of-the-box.

## Why now

You can't run a SaaS in production without seeing it. CloudWatch alone tells you the boxes are alive; Sentry tells you what broke. Both at once is the minimum viable observability.

## Files touched

**New:**
- `src/observability/__init__.py`
- `src/observability/sentry.py` — `init_sentry()` called from app + worker startup
- `src/observability/logging.py` — structlog configurator
- `src/observability/metrics.py` — CloudWatch custom metrics emitter (PutMetricData)
- `tests/unit/test_observability_init.py`

**Modified:**
- `src/api/app.py` — call `init_sentry()` + `configure_logging()` on startup
- `src/worker/scheduler.py` — same
- `src/agent/nodes/run_detectors.py` — emit `taa.alerts.created` metric
- `src/worker/bullhorn_sync.py` — emit `taa.sync.placements_upserted` and `taa.sync.duration_ms`
- `pyproject.toml` — add `sentry-sdk[fastapi]>=2`, `structlog>=24`

## Existing code to reuse

- All graph nodes already use `logging.getLogger(__name__)` per CLAUDE.md style. We replace those module-level imports with `structlog.get_logger(__name__)` — drop-in compatible signature.

## Sentry config

```python
sentry_sdk.init(
    dsn=settings.SENTRY_DSN,
    environment=settings.ENVIRONMENT,
    release=settings.GIT_SHA,
    traces_sample_rate=0.05,             # 5% transactions for cost
    profiles_sample_rate=0.0,            # off for v1
    integrations=[
        FastApiIntegration(),
        AsyncioIntegration(),
        SqlalchemyIntegration(),
    ],
    before_send=scrub_pii,               # remove phone numbers, names from events
    send_default_pii=False,
)
```

`scrub_pii` redacts E.164 phone numbers, candidate names, recruiter emails from event payloads. Stack traces stay; values are replaced with `[REDACTED]`.

## Structlog config

```python
structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
    logger_factory=structlog.PrintLoggerFactory(),
    cache_logger_on_first_use=True,
)
```

Every log line gets `tenant_id`, `alert_id`, `request_id` (when in HTTP context) via contextvars — set in middleware.

## CloudWatch custom metrics

Namespace: `TAA/<env>`. Emitted as fire-and-forget `PutMetricData` calls (batched per minute via a small in-memory buffer).

| Metric | Unit | Dimensions | Where emitted |
|---|---|---|---|
| `alerts.created` | Count | `tenant_id`, `alert_type` | `run_detectors` |
| `alerts.resolved` | Count | `tenant_id`, `resolution` | `close_alert` |
| `sync.placements_upserted` | Count | `tenant_id` | `bullhorn_sync` |
| `sync.duration_ms` | Milliseconds | `tenant_id` | `bullhorn_sync` |
| `sms.sent` | Count | `tenant_id` | `send_sms` |
| `email.sent` | Count | `tenant_id` | `send_recruiter_email` |
| `email.bounced` | Count | `tenant_id`, `bounce_type` | bounce handler |
| `bh.api_call` | Count | `endpoint`, `status_code` | bullhorn ats client |

CloudWatch dashboard (defined in Plan 07 Terraform) shows time series of all eight.

## Alarms

(Defined in Terraform, listed here for context):
- `email.bounced` rate > 5% over 1h → page
- `bh.api_call` 5xx rate > 10% over 15m → page
- `alerts.created` = 0 for >8h on an active tenant → page (means sync or detectors broke silently)
- `sync.duration_ms` p95 > 60s → warn (degraded)

## Tests

1. `test_sentry_init_uses_dsn_from_settings`
2. `test_sentry_scrub_pii_redacts_phone_numbers_in_event_message`
3. `test_logging_outputs_json_with_iso_timestamp`
4. `test_log_includes_tenant_id_when_set_via_contextvar`
5. `test_metric_emitter_batches_within_one_minute_window`
6. `test_metric_emitter_drops_silently_on_aws_error` (we never want metrics to break the request path)

## Acceptance criteria

- [ ] All 6 tests green
- [ ] `sentry-sdk`, `structlog` deps added
- [ ] Local: deliberately raise an exception, see it in Sentry within 30s
- [ ] Local: `docker compose -f docker-compose.prod.yml logs api` shows JSON-formatted lines
- [ ] No `print()` left anywhere (`grep -r "print(" src/` returns scripts/ only)
- [ ] No bare-string log messages with PII (review pass)

## Verification

```bash
pytest -x tests/unit/test_observability_init.py

# Local Sentry test
SENTRY_DSN=<dsn> python -c "
import sentry_sdk
from src.observability.sentry import init_sentry
init_sentry()
sentry_sdk.capture_message('TAA local smoke', level='warning')
"

# Local log shape
docker compose -f docker-compose.prod.yml logs api | head -5
# Expect JSON: {"event":"...","level":"info","timestamp":"...","tenant_id":"..."}
```

## Out of scope

- Distributed tracing (OpenTelemetry) — Sentry traces give us 80% for 20% effort
- Per-customer SLAs in dashboard (v1.5)
- Datadog / New Relic / Honeycomb — CloudWatch+Sentry is enough at pilot scale

## Risks

- **Risk:** Sentry events leak PII despite scrubbing.
  **Mitigation:** `send_default_pii=False`; explicit `before_send` scrubber with regex tests; one-time eyeball pass on the first day of real traffic.
- **Risk:** Custom metric calls add latency to hot paths.
  **Mitigation:** all `PutMetricData` calls go through an in-memory buffer flushed every 60s by a background task; failures swallowed.
