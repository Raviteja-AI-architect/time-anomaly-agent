# Plan 13 — Tenant onboarding

**Branch:** `feature/tenant-onboarding`
**Effort:** 1 day
**Depends on:** Plan 12 (production deployed)
**Unblocks:** ability to add the second customer without engineering involvement
**Sub-agent:** `gateway-builder` (for Bullhorn OAuth) + generalist for the CLI

## Goal

A scripted tenant-onboarding flow that, in <10 minutes, takes a new staffing agency from "we want to try this" to "first sync running":

1. Create `tenants` row + initial `dashboard_users` admin row
2. Walk the agency's Bullhorn admin through OAuth so we receive their tokens
3. Encrypt + store tokens in `bullhorn_credentials`
4. Configure Twilio Messaging Service SID for their tenant
5. Override default email/SMS templates if they want
6. Trigger an initial sync
7. Verify alerts begin appearing

For v1, this is a **CLI script + a one-page web form for the OAuth callback**. v1.5 wraps it in an admin UI.

## Why now

Without this, every new tenant is hand-rolled SQL. Fine for tenant #1 — engineering will be in the loop anyway. Becomes painful by tenant #3.

## Files touched

**New:**
- `scripts/bootstrap_tenant.py` — CLI: `--slug --name --admin-email --twilio-msg-sid`
- `src/api/onboarding.py` — `GET /onboarding/bullhorn/start?tenant_slug=…` and `GET /onboarding/bullhorn/callback?code=…&state=…`
- `web/src/pages/OnboardingComplete.tsx` — the success page after OAuth
- `tests/integration/test_onboarding_flow.py`
- `docs/runbooks/onboard-new-tenant.md` — operator-facing checklist

**Modified:**
- `src/api/app.py` — register the onboarding router
- `src/bullhorn/auth.py` — extract a `complete_oauth_flow_for_tenant(tenant_id, auth_code)` helper

## Existing code to reuse

- `src/bullhorn/auth.py` has the OAuth machinery already; we just need the public endpoints
- `bullhorn_credentials` table + Fernet encryption already there
- `dashboard_users` insert pattern from existing seeders
- `tenants` table already supports `twilio_messaging_service_sid` column

## CLI shape — `scripts/bootstrap_tenant.py`

```
USAGE: python scripts/bootstrap_tenant.py --slug ACME --name "ACME Recruiting" \
                                          --admin-email admin@acme.com \
                                          --twilio-msg-sid MGxxxxxxxx

Steps:
  1. INSERT tenants (slug, name, twilio_messaging_service_sid).
  2. Generate a temporary password; INSERT dashboard_users (admin role).
  3. Print a one-time URL: https://hitl.<domain>/onboarding/bullhorn/start?tenant_slug=ACME&token=<one-time>
     This token is signed with JWT_SECRET, expires in 24h.
  4. Email the temporary password to admin-email via SES (with SES sandbox exit, or to a verified addr).
  5. Print final instructions to operator.
```

## OAuth flow

1. Operator sends agency admin the one-time URL.
2. Agency admin visits → web page explains what's about to happen → click "Authorize."
3. Browser is redirected to Bullhorn's `oauth/authorize` URL with our `client_id`, `redirect_uri=https://hitl.<domain>/onboarding/bullhorn/callback`, and the tenant_slug embedded in `state`.
4. Bullhorn shows their existing login screen → they log in → redirect back with `?code=...&state=...`.
5. Our callback handler:
   - Verify state token (signed JWT, prevents CSRF)
   - Exchange code for access_token + refresh_token (Bullhorn `oauth/token`)
   - Do REST login to get `restUrl`
   - Encrypt tokens with `BULLHORN_CREDS_KEK`
   - Insert into `bullhorn_credentials` (or update if exists)
   - Trigger a one-shot sync (enqueue a "sync this tenant now" SQS message)
6. Render `OnboardingComplete.tsx` showing "✓ Bullhorn connected. Initial sync started — alerts will start appearing in your dashboard within 5 minutes."

## Operator-facing runbook (`docs/runbooks/onboard-new-tenant.md`)

```markdown
1. Get from agency:
   - Legal name + slug (lowercase, kebab-case, no spaces)
   - Admin email
   - Bullhorn account ID (informational; OAuth doesn't actually need it)
   - Twilio Messaging Service SID (provisioned per tenant by us)

2. Run:
   $ python scripts/bootstrap_tenant.py --slug ... --name ... --admin-email ... --twilio-msg-sid ...

3. Send the one-time URL + temporary-password email to the agency admin.

4. Schedule a 30-min call to walk them through:
   - Click the OAuth link, authorize Bullhorn
   - Log into HITL dashboard with the temp password
   - Force-change password
   - Show them around the queue

5. After 5 minutes, verify in CloudWatch:
   - taa.sync.placements_upserted increased for this tenant
   - At least one alert appeared (or zero with confirmation that this agency has zero current anomalies)
```

## Tests

1. `test_bootstrap_creates_tenant_and_admin_user`
2. `test_bootstrap_rejects_duplicate_slug`
3. `test_oauth_callback_verifies_state_token`
4. `test_oauth_callback_rejects_expired_state`
5. `test_oauth_callback_stores_encrypted_tokens`
6. `test_oauth_callback_triggers_initial_sync_via_sqs`
7. `test_initial_sync_runs_to_completion_for_new_tenant` (integration)

## Acceptance criteria

- [ ] All 7 tests green
- [ ] Bootstrap script tested end-to-end against staging (or a second pilot tenant)
- [ ] One-time URL token signed + verified
- [ ] Bullhorn tokens stored encrypted; verified by attempting decrypt with KEK
- [ ] `OnboardingComplete.tsx` renders correctly
- [ ] Operator runbook walked through with a non-engineer once

## Verification

```bash
# Sandbox tenant
python scripts/bootstrap_tenant.py --slug pilot-2 --name "Pilot 2" \
       --admin-email test@verified.com --twilio-msg-sid MG...

# Manual: visit the one-time URL, complete OAuth, watch sync run
# Then:
docker exec ... psql ... -c "SELECT slug, last_sync_at FROM tenants;"
```

## Out of scope

- Self-service signup landing page (v2 — for now we sell hand-to-hand)
- Stripe billing integration (v2)
- Removing a tenant (v1.5 — manual SQL is fine for now)
- Editing tenant settings via UI (v1.5)

## Risks

- **Risk:** OAuth callback URL must be pre-registered in Bullhorn as our `redirect_uri`. Per-tenant or once?
  **Mitigation:** Bullhorn allows multiple redirect URIs per OAuth app; our app config has `https://hitl.newburypartners.com/onboarding/bullhorn/callback` registered once, used for all tenants. Verify during Plan 13.
- **Risk:** Agency admin clicks the URL twice → state token replay.
  **Mitigation:** state token is single-use; mark as consumed in Redis after first callback.
- **Risk:** Initial sync for a large agency takes >5 min and operator/admin gets confused.
  **Mitigation:** UI shows "Initial sync running — refresh in 5–10 minutes" with a polling indicator backed by `tenants.last_sync_at`.
