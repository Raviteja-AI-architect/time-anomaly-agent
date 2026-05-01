# Time Anomaly Agent — Detector Specification

Extracted from BRD v2 (`time_anomaly_agent_brd_v2.docx`). This file is the authoritative spec for detector behavior. If the BRD updates, update this file.

---

## Detection Universe (what to scan)

For every active placement, the detector evaluates:
- **Last week** — all 7 period-end dates within the trailing 7 days
- **Backlog** — any timesheets from previous periods still in status `New` or `Draft`

A placement that has ended (`status` in {Completed, Terminated, Resigned}) before the period being scanned is excluded.

---

## Group A — Missing Time

### A1 — First Miss

**Trigger:** No timesheet exists for the placement + period (or exists with status `New` / `Draft` and no hours).

**First-miss qualifier:** The placement does NOT have a missing timesheet for the **previous** pay period. (If it does, it's A2 territory.)

**Severity:** `MEDIUM` initially. Escalates to `HIGH` if unresolved past SLA.

**Suppression:**
- Permanent or matching cycle exception in `exception_registry` for `(placement, alert_type='A1')`
- Open alert already exists for `(placement, period, A1)` — idempotency

### A2 — Consecutive Missing Time

**Trigger:** Timesheet missing for `N` or more consecutive periods, where `N` comes from `agent_settings` key `consecutive_missing_threshold` (default 2).

**Severity:** `HIGH` always.

**Suppression:** same pattern as A1 with `alert_type='A2'`.

---

## Group B — Unapproved Time

**Status:** BRD section incomplete. Detector is a stub that raises `NotImplementedError` with the BRD-tagged TODO comment. Fill in when BRD is updated.

---

## Group C — Hours Over Limit & Variance

Four alert types share a single detector.

### C_REG — Regular hours over limit

**Trigger:** `timesheet.hours_reg > config.reg_hours_limit`

**Eligibility:** `placement.employment_type = 'W2'` ONLY.
- If `employment_type` is NULL → skip with INFO log (unknown classification)
- If `employment_type` ≠ 'W2' → skip silently

**Severity:** `HIGH`

### C_OT — Overtime hours over limit

**Trigger:** `timesheet.hours_ot > config.ot_hours_limit`

**Eligibility:** `placement.employment_type = 'W2'` ONLY (same NULL handling as C_REG).

**Severity:** `HIGH`

### C_TOTAL — Total hours over limit

**Trigger:** `timesheet.hours_total > config.total_hours_limit`

**Eligibility:** ANY employment_type, including NULL.

**Severity:** `HIGH`

### C_VARIANCE — Hours deviate from expected average

**Trigger:** `abs(actual - expected) / expected > config.variance_tolerance`

Where:
- `actual` = `timesheet.hours_total` for the period
- `expected` = result of `IBenchmarkProvider.get_expected(placement, period)`
- `tolerance` = config (e.g. 0.20 = 20%)

**Benchmark comparison basis** (config: `variance_comparison_basis`):
- `employee` (default) — average of this employee's last N periods on this placement
- `placement` — average of all employees on this same placement
- `role` — average for the same job title across the tenant
- `client` — average for the same client_corporation_id across the tenant

**Lookback window** from `agent_settings` key `variance_lookback_periods` (default 8).

**Insufficient data:** If fewer than 3 historical periods exist for the chosen basis, return None — do not fire C_VARIANCE.

**Eligibility:** ANY employment_type.

**Severity:** `MEDIUM`

---

## Cross-Cutting Rules (apply to all detectors)

### Idempotency

A detector run on the same `(tenant_id, placement_id, period_end_date, alert_type)` returns the same result. The detector returns `AlertCandidate` objects; the caller persists them with the `UNIQUE (tenant_id, placement_id, period_end_date, alert_type)` constraint serving as the idempotency key.

### Suppression check (one query)

```sql
SELECT 1 FROM exception_registry
WHERE tenant_id = :tenant_id
  AND placement_id = :placement_id
  AND alert_type = :alert_type
  AND (
    scope = 'PERMANENT'
    OR (scope = 'CYCLE' AND period_end_date = :as_of_period)
  )
LIMIT 1;
```

The CHECK constraint on `exception_registry` enforces:
- `PERMANENT` rows have `period_end_date IS NULL`
- `CYCLE` rows have `period_end_date NOT NULL`

### Duplicate alert check

```sql
SELECT 1 FROM agent_alerts
WHERE tenant_id = :tenant_id
  AND placement_id = :placement_id
  AND period_end_date = :as_of_period
  AND alert_type = :alert_type
  AND state IN ('NEW', 'QUEUED', 'AGENT_PROCESSING', 'WAITING_REPLY', 'HITL_PENDING')
LIMIT 1;
```

Skip the candidate if any open alert exists.

### Disabled detectors (per-tenant kill switch)

If `agent_settings` key `disabled_detectors` (JSONB array) contains the detector's name (e.g. `["a2", "c_variance"]`), the detector returns an empty list immediately. Useful for tenant-specific phased rollouts.

---

## Configuration Keys (in `agent_settings`)

| Key | Type | Default | Used by |
|---|---|---|---|
| `consecutive_missing_threshold` | int | 2 | A2 |
| `reg_hours_limit` | numeric | 40.0 | C_REG |
| `ot_hours_limit` | numeric | 16.0 | C_OT |
| `total_hours_limit` | numeric | 60.0 | C_TOTAL |
| `variance_tolerance` | numeric | 0.20 | C_VARIANCE |
| `variance_lookback_periods` | int | 8 | C_VARIANCE |
| `variance_comparison_basis` | text | "employee" | C_VARIANCE |
| `disabled_detectors` | jsonb array | [] | all |
| `sla_minutes` | int | 1440 | (Phase 3) |

All numeric thresholds are exclusive — a value exactly at the limit does NOT trigger.
