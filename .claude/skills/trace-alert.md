---
name: trace-alert
description: Print the full chronological audit trail for an alert from agent_alert_events.
---

# /trace-alert

Given an `alert_id`, queries `agent_alert_events` and prints every event in chronological order. Useful for debugging stuck alerts, demoing the audit trail, or producing customer-facing incident reports.

## Usage

```
/trace-alert <alert-id>
```

Example:
```
/trace-alert 7c4f1a30-2d59-4d08-a8f5-9b6c84a5e1ad
```

## Steps

1. Validate `<alert-id>` is a UUID. If not, error and stop.
2. Open a tenant-aware DB session. Look up the alert's `tenant_id` first (via `agent_alerts`), then set `app.tenant_id` accordingly.
3. Query: `SELECT * FROM agent_alert_events WHERE alert_id = :id ORDER BY created_at ASC`
4. Print one row per event in this format:
   ```
   <timestamp>  [<node_name>]  <event_type>  <summary>
                actor: <agent | user_id>
                state_before -> state_after  (if state changed)
                payload: <key fields, redact secrets>
   ```
5. Show summary at the end:
   - Total events
   - First event timestamp
   - Last event timestamp
   - Final alert state
   - Duration

## Acceptance

- Output is chronological, easy to read
- No secrets visible (redact phone numbers, API tokens)
- If the alert has zero events, says so explicitly — that's a bug worth flagging
- Works correctly with RLS: cannot see events for an alert in a different tenant
