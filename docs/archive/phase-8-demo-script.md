# Time Anomaly Agent — Demo Script

This walkthrough shows all three alert resolution branches in a single demo session.
Estimated time: 20 minutes end-to-end.

---

## Prerequisites

- Docker Compose services running (`/db-up`)
- `alembic upgrade head` applied
- API server running (`uvicorn src.api.app:app --reload --port 8000`)
- At least one tenant seeded with a placement that has a phone number and recruiter email
- Twilio SMS number configured for the tenant

---

## Setup: Seed Demo Data

```bash
# Start services
docker compose up -d

# Apply migrations
alembic upgrade head

# Seed demo tenant, placement, and missing timesheets (adjust IDs as needed)
psql $DATABASE_ADMIN_URL -c "
INSERT INTO tenants (name, slug, twilio_messaging_service_sid)
VALUES ('Demo Tenant', 'demo', 'MG_your_sid')
RETURNING id;
"
# Note the tenant_id; use it below.

# Seed a placement with a missing timesheet for this week
# (Add rows to placements and leave timesheets empty for the current period)
```

---

## Branch 1: Employee Will Submit (EMPLOYEE_CORRECTED)

**What this shows:** Employee receives an SMS, replies "1" (will submit), recruiter is notified, alert closes automatically.

### Step 1 — Trigger the detector sweep

```bash
# Invoke the agent for the placement with a missing timesheet
python -c "
import asyncio, uuid
from src.agent.graph import build_graph

async def run():
    g = build_graph()
    await g.ainvoke({
        'alert_id': uuid.UUID('<seeded-alert-id>'),
        'tenant_id': uuid.UUID('<tenant-id>'),
        'period_end_date': '2025-03-07',
        'phone_number': '+15555550101',
        'outbound_sms_body': 'Hi Alice, your timesheet for 03/07/2025 is missing...',
        'inbound_sms_body': None,  # will be set by webhook
        'recruiter_email_address': 'recruiter@demo.com',
    }, config={'configurable': {'thread_id': 'demo-thread-1'}})

asyncio.run(run())
"
```

### Step 2 — Observe outbound SMS

`[SCREENSHOT PLACEHOLDER: Twilio console showing outbound message to +15555550101]`

The employee receives:
```
Hi Alice, your timesheet for the week ending 03/07/2025 has not been submitted.

Please reply with a number:
1 - I will submit it shortly
2 - I already submitted it
3 - I am no longer on this assignment
4 - I need help
```

### Step 3 — Employee replies "1"

Simulate an inbound webhook (or reply from a real phone):

```bash
curl -X POST http://localhost:8000/sms/inbound \
  -d "From=+15555550101&Body=1&To=+15551234567" \
  -H "Content-Type: application/x-www-form-urlencoded"
```

### Step 4 — Observe recruiter email

`[SCREENSHOT PLACEHOLDER: Resend dashboard showing email sent to recruiter@demo.com]`

### Step 5 — Verify alert closed

```bash
psql $DATABASE_ADMIN_URL -c "
SELECT id, state, resolution FROM agent_alerts
WHERE tenant_id = '<tenant-id>'
ORDER BY detected_at DESC LIMIT 5;
"
# Expected: state = 'EMPLOYEE_CORRECTED'
```

`[SCREENSHOT PLACEHOLDER: HITL dashboard showing alert in RESOLVED state]`

---

## Branch 2: Human Must Mark DNW (MANUALLY_RESOLVED)

**What this shows:** Employee says "not active" → agent queues HITL → human marks DNW in BTE → alert resolves.

### Step 1 — Run the same detection flow

Same as Branch 1, but this time the employee replies "3".

### Step 2 — Employee replies "3"

```bash
curl -X POST http://localhost:8000/sms/inbound \
  -d "From=+15555550101&Body=3&To=+15551234567" \
  -H "Content-Type: application/x-www-form-urlencoded"
```

### Step 3 — Observe HITL queue in dashboard

`[SCREENSHOT PLACEHOLDER: Dashboard /alerts page showing alert in HITL_PENDING state with recommended action "Mark timesheet DNW in BTE"]`

The agent has populated:
- `hitl_recommended_action`: "Mark timesheet DNW in BTE"
- `hitl_deeplink_url`: deep-link to mypeoplenet.com approval page

### Step 4 — Human performs BTE action

1. Open the BTE deeplink from the dashboard
2. Mark the timesheet DNW in BTE
3. Return to dashboard and click **Confirm BTE Action**

Via API:
```bash
TOKEN="<manager-jwt>"
curl -X POST http://localhost:8000/api/v1/alerts/<alert-id>/confirm-bte-action \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action": "marked_dnw"}'
```

### Step 5 — Human resolves alert

```bash
curl -X POST http://localhost:8000/api/v1/alerts/<alert-id>/resolve \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"resolution": "MANUALLY_RESOLVED", "note": "Marked DNW in BTE on 2025-03-10."}'
```

`[SCREENSHOT PLACEHOLDER: Dashboard showing alert state=CLOSED, resolution=MANUALLY_RESOLVED]`

---

## Branch 3: Agent Auto-Resolves Ended Placement (AGENT_AUTO_RESOLVED)

**What this shows:** Agent determines placement ended, performs BH writes (end date + status + note), closes with AGENT_AUTO_RESOLVED.

### Step 1 — Trigger BH write sub-chain

After the multi-turn SMS conversation collects end date and reason, the agent executes:
- `update_placement_end_date`
- `update_placement_status` (Completed)
- `add_placement_note`

```bash
python -c "
import asyncio, uuid
from datetime import date
from src.agent.nodes.update_placement_end_date import update_placement_end_date
from src.agent.nodes.update_placement_status import update_placement_status
from src.agent.nodes.add_placement_note import add_placement_note
from src.agent.nodes.set_resolution_state import set_resolution_state
from src.agent.nodes.close_alert import close_alert

state = {
    'alert_id': uuid.UUID('<alert-id>'),
    'tenant_id': uuid.UUID('<tenant-id>'),
    'placement_id': uuid.UUID('<placement-id>'),
    'period_end_date': date(2025, 3, 7),
    'alert_state': 'AGENT_PROCESSING',
    'confirm_intent_confirmed': True,
    'new_placement_end_date': date(2025, 3, 5),
    'new_placement_status': 'Completed',
    'placement_note_text': 'Employee confirmed: no longer on assignment as of 03/05/2025.',
    'pending_bh_action': 'update_placement_end_date',
}

async def run():
    await update_placement_end_date(state)
    await update_placement_status(state)
    await add_placement_note(state)
    r = await set_resolution_state(state)
    print('Resolution:', r['alert_state'])
    await close_alert({**state, 'alert_state': r['alert_state']})

asyncio.run(run())
"
```

### Step 2 — Verify alert

```bash
psql $DATABASE_ADMIN_URL -c "
SELECT state FROM agent_alerts WHERE id = '<alert-id>';
"
# Expected: AGENT_AUTO_RESOLVED
```

`[SCREENSHOT PLACEHOLDER: Dashboard showing three audit events for the BH writes plus the close event]`

---

## SMS Reply Flow (Summary)

```
Agent → Employee SMS:
  "Hi Alice, your timesheet for 03/07/2025 is missing...
   1 - I will submit it shortly
   2 - I already submitted it
   3 - I am no longer on this assignment
   4 - I need help"

Employee → "1"  →  EMPLOYEE_CORRECTED (recruiter email sent)
Employee → "2"  →  EMPLOYEE_CORRECTED (alert closed silently)
Employee → "3"  →  HITL_PENDING (human marks DNW)  →  MANUALLY_RESOLVED
Employee → "4"  →  HITL_PENDING (full escalation)
```

---

## Reset Between Demos

```bash
# Delete all alerts + events + SMS conversations for the demo tenant
psql $DATABASE_ADMIN_URL -c "
DELETE FROM agent_alerts WHERE tenant_id = '<tenant-id>';
-- Cascades to agent_alert_events, sms_conversations, email_sends
"

# Optionally reset placement status
psql $DATABASE_ADMIN_URL -c "
UPDATE placements SET status = 'Active', end_date = NULL
WHERE tenant_id = '<tenant-id>';
"
```

Or use the `/db-reset` Makefile target if configured:
```bash
make db-reset TENANT_ID=<tenant-id>
```

---

## Known Demo Gotchas

- BH write nodes are **stubs** — they run `SELECT 1` rather than real Bullhorn API calls until the gateway is swapped in. All other flows are live.
- Group B detection is stubbed and will never fire during demo.
- The `/db-reset` target re-seeds default message templates automatically; custom templates must be re-inserted manually if deleted.
