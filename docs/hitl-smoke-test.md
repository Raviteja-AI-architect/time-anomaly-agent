# HITL Dashboard — Manual Smoke Test

## Prerequisites

1. Docker Compose services up and migrations applied:
   ```bash
   docker compose up -d postgres
   alembic upgrade head
   ```

2. Create a test dashboard user in psql:
   ```sql
   -- Using Python to generate the hash first:
   -- python -c "from passlib.context import CryptContext; c = CryptContext(schemes=['pbkdf2_sha256']); print(c.hash('demo1234'))"

   INSERT INTO tenants (name, slug) VALUES ('Demo Corp', 'demo-corp')
   ON CONFLICT DO NOTHING;

   INSERT INTO dashboard_users (tenant_id, email, hashed_password, role, full_name)
   SELECT id, 'demo@example.com', '<hash from above>', 'manager', 'Demo Manager'
   FROM tenants WHERE slug = 'demo-corp';
   ```

3. Start the API server:
   ```bash
   uvicorn src.api.app:app --reload --port 8000
   ```

4. Start the frontend dev server:
   ```bash
   cd web && npm install && npm run dev
   ```
   Open [http://localhost:5173](http://localhost:5173).

## Smoke Test Steps

### 1. Login page

- Navigate to `/login`
- Enter email `demo@example.com`, password `demo1234`, tenant slug `demo-corp`
- Click **Sign in**
- Expected: redirect to `/queue`

- Enter wrong password → expected: error message, stay on `/login`
- Enter unknown tenant slug → expected: error message, stay on `/login`

### 2. Queue page (`/queue`)

- Confirm table renders with columns: Employee, Type, Severity, Period end, State, Age
- Age pill is green (< 24h), yellow (24–48h), or red (> 48h)
- Apply **State = HITL_PENDING** filter → table refreshes; count updates
- Apply **Severity = HIGH** filter → rows filtered
- If > 25 rows: pagination prev/next buttons appear and navigate pages
- Click any row → navigate to `/alerts/:id`

### 3. Alert detail page (`/alerts/:id`)

**Metadata card:**
- Shows employee name, client, job title, period end, type
- Severity and state badges render with correct colours
- Resolution badge visible if alert is already CLOSED

**Recommended action card:**
- Visible when alert has a HITL event with `hitl_recommended_action`
- "Open in BTE ↗" button opens `https://www.mypeoplenet.com/...?AssignmentNo=X&WeekEnding=Y` in a new tab
- Confirm the `AssignmentNo` matches the Bullhorn placement ID and `WeekEnding` matches the pay period end date

**SMS conversation:**
- Visible when an SMS conversation exists for the alert
- Agent messages on the left (gray bubble), employee messages on the right (blue bubble)
- If no conversation: shows "No SMS conversation recorded."

**Audit timeline:**
- Collapsed by default; click to expand
- Shows all events in reverse-chronological order with event_type, actor, timestamp

**Action buttons (HITL_PENDING state + manager/admin role only):**
- Five buttons: "I marked it DNW", "I reversed the DNW", "Manually resolved", "Permanent exception", "Cycle exception"
- Viewer role: no buttons rendered

### 4. Confirm BTE action

- With a HITL_PENDING alert open, click **I marked it DNW**
- Confirmation modal appears with description text
- Click **Yes, I marked it DNW**
- Expected: modal closes; alert state badge updates to `AGENT_PROCESSING`
- Repeat with **I reversed the DNW**

### 5. Manual resolution

- With a HITL_PENDING alert open, click **Manually resolved**
- Modal appears with optional note field
- Enter note, click **Confirm resolution**
- Expected: alert state → `CLOSED`, resolution badge → `MANUALLY_RESOLVED`
- Action buttons no longer visible (alert is now CLOSED)

### 6. Exception resolution

- With a HITL_PENDING alert open, click **Permanent exception**
- Enter a note and confirm
- Expected: alert state → `CLOSED`, resolution → `PERMANENT_EXCEPTION`
- Verify in the DB that an `exception_registry` row was created:
  ```sql
  SELECT * FROM exception_registry WHERE notes = '<your note>';
  ```

- Repeat with **Cycle exception** → scope = 'CYCLE', `period_end_date` is set

### 7. Auth guard

- Log out (Sign out button in header)
- Navigate to `/queue` directly → redirect to `/login`
- Navigate to any `/alerts/:id` → redirect to `/login`

### 8. API direct tests (curl)

```bash
# Login
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"demo@example.com","password":"demo1234","tenant_slug":"demo-corp"}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# List alerts
curl -s http://localhost:8000/api/v1/alerts \
  -H "Authorization: Bearer $TOKEN" | python -m json.tool

# BTE deeplink
ALERT_ID=<uuid from list>
curl -s "http://localhost:8000/api/v1/alerts/$ALERT_ID/bte-deeplink" \
  -H "Authorization: Bearer $TOKEN"
```

## Pass criteria

- All 7 UI flows complete without errors
- Action buttons absent for viewer-role user
- Alert state transitions visible in real time after actions
- Exception rows appear in `exception_registry` after exception resolutions
- Unauthenticated requests redirect to `/login`
