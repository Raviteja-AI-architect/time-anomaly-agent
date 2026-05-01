# Bullhorn API Reference (for Time Anomaly Agent)

This folder is the local cache of Bullhorn API references the gateway-builder reads. Source of truth: <https://bullhorn.github.io/rest-api-docs/index.html>. This file is a focused subset — only the endpoints/patterns the agent actually uses.

## Scope

**In scope:**
- BH1 ATS REST API (the public one at `bullhorn.github.io`)

**Out of scope (HITL-only, never automated):**
- BTE (`mypeoplenet.com`, `bte.bullhornstaffing.com`) — no public API exists
- Browser automation against any Bullhorn surface
- Any AJAX replay against undocumented endpoints

If you need a BTE action in code, you're doing it wrong. BTE actions are queued in the dashboard for a human to perform.

---

## 1. Authorization Flow

OAuth 2.0 + REST login → BhRestToken.

**Step 1 — OAuth authorize:**
```
GET https://auth.bullhornstaffing.com/oauth/authorize
  ?client_id=<CLIENT_ID>
  &response_type=code
  &username=<svc_user>
  &password=<svc_password>
  &action=Login
```
Returns: redirect with `?code=<auth_code>`

**Step 2 — Exchange for access token:**
```
POST https://auth.bullhornstaffing.com/oauth/token
  ?grant_type=authorization_code
  &code=<auth_code>
  &client_id=<CLIENT_ID>
  &client_secret=<CLIENT_SECRET>
```
Returns: `{ access_token, refresh_token, expires_in }`

**Step 3 — REST login:**
```
GET https://rest.bullhornstaffing.com/rest-services/login
  ?version=*
  &access_token=<access_token>
```
Returns: `{ BhRestToken, restUrl }`

**Subsequent requests:**
- All API calls use the per-tenant `restUrl` returned by Step 3
- Include `BhRestToken=<token>` as a query param OR `BhRestToken: <token>` header
- On 401: refresh access_token via `grant_type=refresh_token`, then re-do Step 3

**Implementation notes:**
- Cache `BhRestToken` per tenant in memory, TTL = `expires_in - 60s`
- Cache `restUrl` per tenant — different Bullhorn customers land on different cluster URLs (e.g. `rest91.bullhornstaffing.com`, `rest61.bullhornstaffing.com`)

---

## 2. Generic Entity Patterns

Bullhorn exposes most entities through the same CRUD shape. We use this pattern for `Placement`, `Note`, `BillableCharge`.

### Read one
```
GET <restUrl>/entity/Placement/<id>?fields=id,status,dateBegin,dateEnd,...
```

### Update
```
POST <restUrl>/entity/Placement/<id>
Content-Type: application/json
Body: { "dateEnd": "2026-04-30", "status": "Completed" }
```

### Create
```
PUT <restUrl>/entity/Note
Content-Type: application/json
Body: { "personReference": { "id": <recruiterUserId> }, "comments": "...", ... }
```

### JPQL Query (search)
```
GET <restUrl>/query/Placement?where=<JPQL>&fields=id,status&start=0&count=20
```

### Metadata (field discovery)
```
GET <restUrl>/meta/Placement?fields=*
```
Use this once during Phase 4 to confirm the exact field names for status, dateEnd, etc.

---

## 3. Endpoints the Gateway Will Use

### get_placement
```
GET /entity/Placement/<placement_id>
  ?fields=id,status,dateBegin,dateEnd,employmentType,
          payRate,billRate,overtimeRate,
          candidate(id,firstName,lastName,phone,email,mobile),
          owner(id,firstName,lastName,email),
          clientCorporation(id,name)
```
Returns: `{ data: { ...Placement } }`

### update_placement_end_date
```
POST /entity/Placement/<placement_id>
Body: { "dateEnd": "<YYYY-MM-DD>" }
```
Returns: `{ changedEntityType, changedEntityId, changeType }`

### update_placement_status
```
POST /entity/Placement/<placement_id>
Body: { "status": "<Completed|Terminated|Resigned>" }
```

> ⚠️ Verify exact status string values via `GET /options/PlacementStatusLookup` or `GET /meta/Placement` during Phase 4 — they may be tenant-customized.

### add_placement_note
```
PUT /entity/Note
Body: {
  "comments": "<body>",
  "action": "Note",
  "isDeleted": false,
  "personReference": { "id": <recruiterUserId> },   // optional
  "placements": [ { "id": <placement_id> } ]
}
```
> The Note → Placement association may need to be created via a separate `PUT /entity/Note/<noteId>/placements/<placementId>` association call. Verify in Phase 4 with the metadata endpoint.

### set_charge_hold / release_charge_hold
```
POST /entity/BillableCharge/<billable_charge_id>
Body: { "status": "Hold", "comments": "<reason>" }     // hold
Body: { "status": "Active" }                            // release
```
> ⚠️ `BillableCharge` is not in the public REST docs, but Cortney confirmed it lives in BH1. Discover the exact field names via `GET /meta/BillableCharge` during Phase 4. The pattern above is the expected shape — adjust based on metadata.

### get_placement_timesheets

**RESOLVED 2026-05-01:** `Timesheet` is a first-class entity in BH1 ATS REST API. Confirmed by Cortney + verified at <https://bullhorn.github.io/rest-api-docs/entityref.html#timesheet>.

```
GET /query/Timesheet
  ?where=placement.id=<placement_id>
  &fields=id,endDate,hoursWorked,timesheetEntryApprovalStatusLookup,
          processingStatus,dateLastModified,dateAdded,
          lastTimeSheetVersion(id),externalID
  &orderBy=-endDate
  &count=20
```

**Key fields:**
| Field | Type | Use |
|---|---|---|
| `id` | Integer | PK |
| `placement.id` | Integer (to-one) | links to placement |
| `candidate.id` | Integer (to-one) | for SMS routing |
| `clientCorporation.id` | Integer (to-one) | for variance "client" basis |
| `endDate` | Date | period end date — detector primary key |
| `hoursWorked` | BigDecimal | total hours (C_TOTAL + C_VARIANCE) |
| `timesheetEntryApprovalStatusLookup` | enum | Draft / Submitted / Approved / Completed / Rejected |
| `processingStatus` | enum | Pending / Evaluating / Processing / Completed / Failed |
| `dateLastModified` | Timestamp | sync watermark |
| `lastTimeSheetVersion` | to-one → TimesheetVersion | **likely where REG/OT split lives — confirm via metadata in Phase 4** |
| `externalID` | String | BTE TimeHistory bridge (useful for HITL BTE deeplink) |

**Detector mapping:**
- "Missing" = no Timesheet row for `(placement, endDate)` OR row exists with status `Draft`
- Total hours = `hoursWorked`
- REG / OT split = TBD — read from `TimesheetVersion` or `TimesheetEntry` (child entity)

**Pending:** confirm REG/OT split source. Run `GET /meta/TimesheetVersion` and `GET /meta/TimesheetEntry` in Phase 4.

---

## 4. Error Codes (relevant ones)

| Status | Body | Meaning | Gateway response |
|---|---|---|---|
| 200 | `{ data: ... }` | OK | Return parsed dataclass |
| 400 | `{ errorMessage }` | Validation failed | Raise `BullhornValidationError` |
| 401 | `{ errorMessage: "Unauthorized" }` | Token expired or missing | Refresh token, retry once |
| 404 | `{ errorMessage }` | Entity not found | Raise `BullhornNotFound` |
| 429 | `{ errorMessage }` | Rate limited | Backoff (exp), retry up to 3x |
| 5xx | varies | Bullhorn-side error | Retry up to 3x with backoff, then raise `BullhornServerError` |

Rate limits: Bullhorn-side, varies by customer plan. Include `X-RateLimit-Remaining` header check on responses, log when low.

---

## 5. Response Shapes (typed dataclasses we'll generate)

The gateway converts raw JSON to typed dataclasses. Don't return raw dicts to callers.

```python
@dataclass(frozen=True)
class Placement:
    id: int
    status: str
    date_begin: date
    date_end: date | None
    employment_type: str | None
    pay_rate: Decimal | None
    bill_rate: Decimal | None
    candidate: Candidate          # nested
    owner: BullhornUser | None    # recruiter
    client_corporation: ClientCorporation

@dataclass(frozen=True)
class Note:
    id: int
    comments: str
    action: str
    date_added: datetime
    person_reference_id: int | None

@dataclass(frozen=True)
class BillableCharge:
    id: int
    status: str
    comments: str | None
    placement_id: int

@dataclass(frozen=True)
class WriteResult:
    entity_type: str
    entity_id: int
    change_type: str            # "INSERT" | "UPDATE"
    dry_run: bool = False
```

---

## 6. Things NOT Documented Here

These are explicit gaps that need confirmation before Phase 4 implementation:

1. **Exact `BillableCharge` schema** — confirm via metadata endpoint
2. **Exact `Placement.status` enum values** — confirm via options or metadata
3. **Note → Placement association mechanism** — single PUT vs separate association call
4. ~~**Timesheet readability**~~ ✅ RESOLVED 2026-05-01 — Timesheet is a first-class entity, see endpoint section above
5. **REG / OT hours split** — `hoursWorked` is total only. Drill into `TimesheetVersion` or `TimesheetEntry` via `GET /meta/TimesheetVersion` in Phase 4
6. **Per-tenant `restUrl` cluster** — discovered at REST login time, cached per tenant

Phase 4 begins by hitting the metadata endpoints once for the demo tenant and recording the actual schemas. Update this README with what we find.

---

## 7. Update Log

| Date | Change | Source |
|---|---|---|
| 2026-05-01 | Initial extraction from public REST docs + Cortney's clarifications | <https://bullhorn.github.io/rest-api-docs/index.html> + Slack thread |
| 2026-05-01 | Resolved Timesheet readability — full entity schema added | <https://bullhorn.github.io/rest-api-docs/entityref.html#timesheet> + Cortney confirmation |
