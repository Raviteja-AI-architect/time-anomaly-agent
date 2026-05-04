# ADR 002 — AWS SES over Resend for outbound email

**Status:** Accepted
**Date:** 2026-05-03
**Decision-makers:** Raviteja Annam

## Context

Existing code in `src/email/resend_client.py` integrates Resend. We're now committed to AWS for everything else. Continuing with Resend keeps developer ergonomics; switching to SES consolidates the vendor list and cuts cost.

## Decision

**Replace Resend with AWS SES** before first production deploy.

## Rationale

- One fewer vendor on the security questionnaire.
- One fewer secret in Secrets Manager (SES uses IAM, no API key).
- $0.10 per 1,000 emails vs Resend's $20/mo flat → margin friendly at pilot volume.
- SES bounce + complaint events flow to SNS → easy to wire bounce handling and protect sender reputation. Resend has webhooks but SNS is already part of our perimeter.
- Existing `send_email(...)` function signature in `src/email/resend_client.py` becomes the contract. The new `src/email/ses_client.py` implements the same signature using `boto3` (sync wrapped in `asyncio.run_in_executor`). Zero ripple to graph nodes that call it.

## Alternatives considered

- **Stay on Resend** — better DX, cleaner API. Rejected: vendor consolidation + cost won.
- **Postmark** — gold standard for transactional. Rejected: more expensive, doesn't justify when we already have SES.
- **SendGrid** — reputation has slipped. Rejected on quality.

## Consequences

- One feature branch (`feature/aws-ses`) replaces the client. ~1 day work.
- Need to verify our sending domain in SES and exit the SES sandbox before we can email arbitrary recipients.
- Need an SNS topic + Lambda or worker subscriber for bounce/complaint handling — `email_sends` table gets a new column or sibling table to record bounces.
- Tenant-specific From-addresses possible later via `MAIL FROM` domain per tenant if needed.

## Revisit when

If sending volume jumps past ~1M emails/month and dedicated IP becomes worth it, evaluate SES dedicated IPs vs moving to a transactional specialist.
