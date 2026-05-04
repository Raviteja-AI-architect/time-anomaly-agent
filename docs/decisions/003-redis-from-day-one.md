# ADR 003 — ElastiCache Redis from day one

**Status:** Accepted
**Date:** 2026-05-03
**Decision-makers:** Raviteja Annam

## Context

The Bullhorn `BhRestToken` is per-tenant and short-lived (TTL ~10 min from `expires_in`). When we run more than one worker replica, each replica refreshing tokens independently means:

1. Wasted Bullhorn token requests (potential rate-limit pressure).
2. Race conditions where two replicas hold different tokens for the same tenant simultaneously.
3. Twilio webhook handler (in API task) and sync worker (in worker task) need to share the same token state.

A simple in-process dict works for one replica. It does not work for the architecture we are deploying (1 API task + 1 worker task = 2 replicas already on day one).

## Decision

**Provision AWS ElastiCache Redis (`cache.t4g.micro`, single node) from day one** and use it as the shared cache for `BhRestToken` + per-tenant `restUrl` + future rate-limit counters.

## Rationale

- ~$15/mo at the smallest size — negligible vs the alternative of subtle multi-replica bugs.
- Adding Redis later means a migration: in-process state becomes Redis state, all callers have to change. Adding it now is one client wrapper module.
- Same Redis can later host: idempotency keys for SES sends, per-tenant rate-limit token buckets, queue locks.
- Native AWS service inside the same VPC — no extra vendor.

## Alternatives considered

- **In-process dict, only** — works only with strict single-replica ECS. Rejected: API and worker are separate tasks; even before scaling, we have two replicas.
- **Postgres as cache** — feasible (`SELECT ... FOR UPDATE`) but adds DB load for high-frequency token reads. Rejected on hot-path latency.
- **AWS DynamoDB with TTL** — works, but Redis is simpler and cheaper at this scale.
- **Defer Redis to Step D** — rejected: subtle bugs aren't worth $15/mo savings.

## Consequences

- Worker + API both add a redis client (`redis-py` async). Single shared module: `src/cache/redis_client.py`.
- `bullhorn_credentials.encrypted_access_token` remains the durable store (encrypted at rest in Postgres). Redis is purely the in-memory `BhRestToken` cache that's recomputed on miss.
- Terraform creates an ElastiCache subnet group + security group reachable from ECS tasks.
- One more env var: `REDIS_URL`.

## Revisit when

Multi-region deployment — at that point we'd evaluate ElastiCache Global Datastore or per-region instances.
