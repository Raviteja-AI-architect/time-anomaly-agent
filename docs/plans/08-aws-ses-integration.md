# Plan 08 — AWS SES integration (replace Resend)

**Branch:** `feature/aws-ses`
**Effort:** 0.5 day
**Depends on:** Plan 07 (SES domain identity + SNS topic exist in AWS)
**Unblocks:** real email send-out in production
**Sub-agent:** `ses-builder` (new)

## Goal

Replace `src/email/resend_client.py` with `src/email/ses_client.py` using `boto3`. Same public function signature. Same idempotency contract. Same `email_sends` table (no schema change). Plus an SNS-subscribed Lambda or worker handler for bounce + complaint events.

## Why now

ADR 002 picked SES over Resend. Doing the swap before deploy means we never run Resend in prod.

## Files touched

**New:**
- `src/email/ses_client.py`
- `src/email/bounce_handler.py` — receives SNS-delivered bounce/complaint, marks `email_sends.bounced_at` / `.complained_at`
- `tests/unit/test_ses_client.py`
- `tests/unit/test_bounce_handler.py`
- Migration `013_email_bounce_columns.py` — adds `bounced_at`, `complained_at`, `bounce_reason` to `email_sends`

**Modified:**
- `src/agent/nodes/send_recruiter_email.py` — change import from `resend_client` to `ses_client` (one line)
- `src/api/app.py` — register a webhook route `POST /webhooks/ses-events` for the SNS subscription
- `pyproject.toml` — add `boto3`, `aiobotocore` if we want async; keep `resend` removed

**Removed:**
- `src/email/resend_client.py` (deleted in this branch — code review checks no callers remain)

## Existing code to reuse

| Function | File |
|---|---|
| `send_email(...)` signature | `src/email/resend_client.py` (existing contract) |
| `email_sends` idempotency check | already in code; adapter just changes the underlying transport |
| `write_audit_event` | `src/agent/audit.py` |

## API

```python
async def send_email(
    *,
    tenant_id: UUID,
    to_email: str,
    subject: str,
    body_html: str,
    body_text: str,
    alert_id: UUID,
    template_key: str,
) -> str | None:
    """
    Idempotent. Returns SES message ID, or None if a matching (alert_id, template_key)
    row already exists in email_sends (no-op).

    Raises:
      EmailValidationError on malformed to_email.
      EmailSendError on transient SES failure (caller should retry).
    """
```

Implementation calls `boto3.client('sesv2').send_email(...)` wrapped in `asyncio.run_in_executor`. Uses the AWS SDK default credential chain — IAM task role provides creds in production.

## Bounce/complaint handler

SNS → HTTPS subscription to `POST /webhooks/ses-events` (signature-verified). Body shape per [AWS docs](https://docs.aws.amazon.com/ses/latest/dg/notification-contents.html). Handler:

1. Verify SNS signature (using `aws_sns_message_validator` or hand-rolled).
2. Parse event type: `Bounce` (Permanent / Transient / Undetermined) or `Complaint`.
3. Look up `email_sends` row by `messageId`.
4. Update `bounced_at` or `complained_at`; set `bounce_reason` if applicable.
5. Optionally: mark the recruiter's email invalid in `placements.recruiter_email_invalid_at` so future sends skip them. (Add column in this migration too.)
6. Audit `email.bounced` or `email.complained`.

## Tests

**Unit:**
1. `test_ses_send_email_calls_boto3_with_correct_args`
2. `test_ses_send_email_returns_message_id_on_success`
3. `test_ses_send_email_idempotent_no_op_when_already_sent`
4. `test_ses_send_email_raises_validation_error_on_bad_to_address`
5. `test_ses_send_email_raises_send_error_on_throttling`
6. `test_bounce_handler_marks_email_sends_row_bounced`
7. `test_bounce_handler_ignores_complaint_for_unknown_message_id`
8. `test_bounce_handler_rejects_invalid_sns_signature`
9. `test_bounce_handler_marks_recruiter_email_invalid_on_permanent_bounce`

**Integration:**
10. `test_send_recruiter_email_node_uses_ses_client` — assert via mock that the node's email path lands in SES, not Resend (Resend module no longer imports).

## Acceptance criteria

- [ ] All 10 tests green
- [ ] `pytest -x` full suite green (no Resend-related test fixtures left)
- [ ] `grep -ri "resend" src/ tests/ docs/` returns only ADR 002 mentions
- [ ] Migration `013` clean upgrade + downgrade
- [ ] Manual smoke: `EMAIL_TO_VERIFIED_TEST_ADDRESS` and the email arrives via SES

## Verification

```bash
pytest -x tests/unit/test_ses_client.py tests/unit/test_bounce_handler.py

# Manual (against sandbox SES verified address):
python -c "
import asyncio
from src.email.ses_client import send_email
import uuid
asyncio.run(send_email(
  tenant_id=uuid.uuid4(),
  to_email='your-verified@address.com',
  subject='SES smoke',
  body_html='<p>hi</p>', body_text='hi',
  alert_id=uuid.uuid4(),
  template_key='ses_smoke_test',
))"

# Check bounce by sending to bounce@simulator.amazonses.com
# After a few seconds, check the email_sends table:
docker exec -it ... psql ... -c "SELECT bounced_at, bounce_reason FROM email_sends ORDER BY sent_at DESC LIMIT 1;"
```

## Out of scope

- Per-tenant From-addresses (v2)
- Email templating engine (we already use `message_templates`)
- Click/open tracking — privacy concern, add only if a customer asks
- Outbound email queue (SQS-backed sends) — direct SES call is fine for v1

## Risks

- **Risk:** SES sandbox blocks send to anyone but verified addresses.
  **Mitigation:** AWS support ticket to exit sandbox runs in parallel (Plan 12 runbook). Pilot demo can use verified addresses.
- **Risk:** Removing Resend creates a window where neither works during deploy.
  **Mitigation:** ship behind a feature flag `EMAIL_PROVIDER=ses|resend`, default `ses` after deploy succeeds. Remove flag and Resend code in a follow-up PR.
  **Decision:** flag-then-remove vs hard-cutover. **Hard cutover** for v1 — we're pre-production, no users yet, simpler diff.
