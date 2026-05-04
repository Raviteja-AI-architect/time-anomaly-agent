# ADR 004 — SQS over Postgres-as-queue for the SLA timer

**Status:** Accepted
**Date:** 2026-05-03
**Decision-makers:** Raviteja Annam

## Context

The SLA timer (existing `src/worker/sla_timer_worker.py`) waits for SMS reply timeouts and re-resumes the LangGraph at `parse_reply` with `inbound_sms_body="TIMEOUT"`. Currently uses LocalStack SQS in dev. We need a production-grade queue.

Two options:
1. **AWS SQS** with DLQ — durable, AWS-managed.
2. **Postgres-as-queue** using `SELECT ... FOR UPDATE SKIP LOCKED` — no extra service.

## Decision

**AWS SQS** for the SLA timer queue.

## Rationale

- SQS has dead-letter queues (DLQ) built-in. A Postgres queue would require us to implement DLQ semantics ourselves.
- SQS visibility timeouts + at-least-once delivery semantics are battle-tested. Implementing safely on Postgres is a recurring source of subtle bugs.
- Latency at this scale is irrelevant (SLA timer messages are minutes-to-hours, not seconds).
- SQS cost is ~$0 at pilot scale (free tier covers 1M requests/mo).
- Existing code already targets SQS (LocalStack in dev). Switching to real AWS SQS is one URL change and an IAM role.
- Operationally: SQS console gives us a free observability dashboard (queue depth, age of oldest message, DLQ count).

## Alternatives considered

- **Postgres-as-queue** — simpler stack (no extra service). Rejected because:
  - We have to write the DLQ pattern ourselves.
  - Backpressure / fan-out story is messier.
  - When traffic grows we'd migrate anyway.
- **Redis Streams** — overlaps with the cache Redis. Rejected: mixing cache and durable queue on the same instance is bad blast-radius hygiene.
- **Lambda + EventBridge** — overkill, more moving parts.

## Consequences

- Two SQS queues created by Terraform: `taa-sla-timer` (main) + `taa-sla-timer-dlq` (deadletter, redrive policy: 5 receives → DLQ).
- IAM policy on the worker task allows `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:SendMessage`, `sqs:ChangeMessageVisibility` for the main queue, plus `sqs:SendMessage` from API (to enqueue) and the same.
- CloudWatch alarm: message count in DLQ > 0 → page.

## Revisit when

We add a second queue type (e.g. webhook fan-out, deferred email send) — reconsider if the queue surface justifies a higher-level abstraction (Celery, RQ).
