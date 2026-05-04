# Plan 12 — Deploy runbook + first deploy

**Branch:** `feature/deploy-runbook`
**Effort:** 1 day
**Depends on:** Plans 06–11 all merged
**Unblocks:** real production
**Sub-agent:** `infra-architect`

## Goal

A step-by-step runbook in `docs/runbooks/deploy.md` walked end-to-end, executed once, validated. After this plan, every subsequent deploy is `git push main`.

## Why now

Last mile. Everything is built; this is the choreography of using it for the first time.

## Files touched

**New:**
- `docs/runbooks/deploy.md` — first-time deploy runbook
- `docs/runbooks/rollback.md` — emergency rollback procedure
- `docs/runbooks/operational.md` — daily ops checks
- `scripts/seed_secret.py` — one-shot to populate Secrets Manager from `.env.production`
- `scripts/bootstrap_tenant.py` — minimal CLI to create a tenant + dashboard user (used in Plan 13 too)

**Modified:**
- `README.md` — link to runbooks

## Runbook content (`docs/runbooks/deploy.md`)

```markdown
# Deploy runbook — first production deploy

Pre-flight (you, in any order):
  [ ] AWS account exists, IAM admin user, MFA on root
  [ ] `aws configure` works on your laptop
  [ ] Domain registered, Route 53 hosted zone exists
  [ ] Sentry project created, DSN copied
  [ ] Twilio account, US number bought, 10DLC submitted
  [ ] SES domain identity creation requested (DNS records added)
  [ ] All Bullhorn sandbox creds exported to `.env.production` (locally, never committed)
  [ ] feature/* branches all merged to main; CI green

Bootstrap Terraform backend (one-time, ~5 min):
  $ cd infra
  $ ./bootstrap_backend.sh
  Output: S3 bucket name, DynamoDB table name → put in envs/pilot.s3.tfbackend

Apply infra (~15 min):
  $ terraform init -backend-config=envs/pilot.s3.tfbackend
  $ terraform plan -var-file=envs/pilot.tfvars
  $ terraform apply -var-file=envs/pilot.tfvars
  Output: db_endpoint, redis_endpoint, sqs_main_url, alb_dns_name, secret_arn

Populate Secrets Manager (~2 min):
  $ python ../scripts/seed_secret.py \
      --secret-arn $(terraform output -raw secret_arn) \
      --from-env-file ../.env.production

Wait for SES domain verification + sandbox exit:
  - DNS records propagated → SES status "verified"
  - Sandbox exit ticket: AWS support, ~24h. Use sandbox-verified addresses until then.

Verify Bullhorn sandbox creds work (~2 min):
  $ python ../scripts/verify_bullhorn_note_association.py \
      --tenant-slug pilot-1 --placement-id <real_pid>
  Expected: "RESULT: inline association WORKS" or fallback path note

Build + push images (~5 min):
  $ docker buildx build -f Dockerfile      -t taa-api:v0    --push
  $ docker buildx build -f Dockerfile.worker -t taa-worker:v0 --push

Run migrations on RDS (~1 min):
  $ aws ecs run-task --task-definition taa-migrate \
      --launch-type FARGATE --network-configuration ...
  Wait for task to exit. Verify with `psql` against the RDS endpoint.

Deploy services (~5 min):
  $ aws ecs update-service --cluster taa-pilot --service taa-api \
      --task-definition taa-api:N --force-new-deployment
  $ aws ecs update-service --cluster taa-pilot --service taa-worker \
      --task-definition taa-worker:N --force-new-deployment
  $ aws ecs wait services-stable --cluster taa-pilot \
      --services taa-api taa-worker

Smoke test:
  $ curl https://hitl.<domain>/health
  Expected: {"status":"ok", ...}

  Visit https://hitl.<domain>/login (no users yet — expected to fail until tenant bootstrap)

Bootstrap first tenant (Plan 13 has details):
  $ python ../scripts/bootstrap_tenant.py \
      --slug pilot-1 --name "Pilot Tenant 1" \
      --admin-email me@example.com

Done. From now on, every push to main auto-deploys.
```

## Rollback runbook (`docs/runbooks/rollback.md`)

```markdown
Symptoms → Action

If a deploy goes bad:
  $ aws ecs update-service --cluster taa-pilot --service taa-api \
      --task-definition taa-api:PREVIOUS --force-new-deployment

If a migration corrupts data:
  - Don't downgrade in production (may lose data).
  - Restore RDS from automated snapshot:
    aws rds restore-db-instance-to-point-in-time --source-db-instance-identifier ...
  - Investigate; fix forward in code; never sql-edit prod.

If Twilio webhook is down or signing-key compromised:
  - Rotate Twilio auth token in Twilio console.
  - Update secret in AWS Secrets Manager.
  - Force ECS deploy to pick up new secret.

If Bullhorn token compromised:
  - Rotate `BULLHORN_CREDS_KEK` (use `BULLHORN_CREDS_KEK_PREVIOUS` for grace period).
  - Force re-encrypt: small script that decrypts with old, encrypts with new.
```

## Operational runbook (`docs/runbooks/operational.md`)

Daily checks (5 min):
- CloudWatch dashboard: any flat-line metrics?
- Sentry: any unresolved issues from last 24h?
- SQS DLQ depth = 0?
- Latest `agent_alerts` `created_at` within last 4h for each active tenant?

Weekly:
- RDS storage utilization
- SES bounce + complaint rates < 5%
- Cost report vs budget

Monthly:
- Rotate `JWT_SECRET`
- Review IAM permissions (any unused?)

## Acceptance criteria

- [ ] Runbook walked end-to-end against a fresh AWS account once successfully
- [ ] First deploy live, `/health` returns 200
- [ ] First tenant bootstrapped; login works
- [ ] CloudWatch dashboard populating
- [ ] Sentry receiving heartbeat (not just errors — also a manual `capture_message('boot ok')`)
- [ ] All scripts committed, executable

## Verification

The runbook itself is the verification. Successful completion = success.

## Out of scope

- Multi-environment promotion flow (staging → prod) — v1.5
- Blue/green or canary deploy — ECS rolling update is enough
- Disaster-recovery drill (cross-region restore) — pilot is single-region

## Risks

- **Risk:** First deploy uncovers latent bugs.
  **Mitigation:** runbook is run end-to-end on a sandbox AWS account first if possible.
- **Risk:** Cost surprises on first day.
  **Mitigation:** AWS Budget alarm at $250 set in Plan 07 Terraform.
