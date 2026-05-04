# ADR 001 — AWS over Fly.io for production hosting

**Status:** Accepted
**Date:** 2026-05-03
**Decision-makers:** Raviteja Annam

## Context

Pilot needs hosting for the API + workers + Postgres + queues. Two viable options: Fly.io (simplest, lowest ops cost) or AWS (industry default, what enterprise customers expect on security questionnaires).

## Decision

**AWS** (RDS + ECS Fargate + ALB + SQS + ElastiCache + Secrets Manager).

## Rationale

- Staffing-agency customers — particularly enterprise ones — list AWS in their security questionnaire as the trust default. Fly.io triggers extra back-and-forth.
- AWS has every adjacent service (SES, SNS, SQS, ElastiCache, CloudWatch) under one IAM perimeter. One vendor list line item, not five.
- Cost difference at pilot scale (1–3 tenants) is ~$80/mo vs ~$50/mo. Negligible relative to product revenue.
- Terraform + AWS is the most-documented stack on the planet — lowest risk of "I can't find an example."

## Alternatives considered

- **Fly.io** — simpler ops, faster first deploy, ~30% cheaper. Rejected: enterprise procurement friction, smaller adjacent service ecosystem.
- **Render** — similar to Fly. Same rejection.
- **GCP Cloud Run + Cloud SQL** — works, but Bullhorn customers are AWS-default. Same friction.

## Consequences

- Setup is ~half a day vs ~15 minutes for Fly.
- Monthly cost ~$130 vs ~$50.
- Need IAM discipline from day 1 (admin user, MFA on root, billing alarm).
- Future-proof: when first enterprise customer asks for AWS PrivateLink / VPC peering, we already have the substrate.

## Revisit when

If we ever build a self-serve free tier or a demo environment, Fly may be the right answer for that specifically — but production is AWS.
