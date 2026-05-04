# Plan 07 — Terraform infrastructure

**Branch:** `feature/terraform-infra`
**Effort:** 1.5 days
**Depends on:** Plan 06 (containerize) — needs an image to point ECS at
**Unblocks:** all subsequent deploy plans
**Sub-agent:** `infra-architect`

## Goal

A single Terraform root in `infra/` that, when applied to a fresh AWS account, provisions every resource needed to run TAA in production: networking, RDS, ElastiCache, ECS cluster, ECR repos, ALB, Route 53, ACM, SQS, Secrets Manager, SNS, CloudWatch log groups, IAM roles. Idempotent. Outputs the connection strings the deploy step needs.

## Why now

Step C deploy can't proceed without infra. Terraform first means infra is reviewable, reproducible, auditable.

## Files touched

**New:**
```
infra/
  README.md                      ← how to use
  main.tf                        ← provider config + module composition
  variables.tf                   ← env-specific knobs
  outputs.tf                     ← endpoint URLs, ARNs
  versions.tf                    ← TF + provider version pins
  backend.tf                     ← S3 + DynamoDB state lock
  vpc.tf                         ← default VPC reuse for v1
  rds.tf                         ← RDS Postgres
  elasticache.tf                 ← Redis
  ecr.tf                         ← two repos
  ecs.tf                         ← cluster, task defs, services
  alb.tf                         ← load balancer + target groups + listeners
  route53.tf                     ← A-record for hitl.<domain>
  acm.tf                         ← TLS cert (DNS validation)
  sqs.tf                         ← main + DLQ
  secretsmanager.tf              ← one secret per env
  sns.tf                         ← bounce/complaint topic + SES subscription
  ses.tf                         ← domain identity, DKIM, MAIL FROM
  cloudwatch.tf                  ← log groups + dashboard + alarms
  iam.tf                         ← task roles + execution roles
  envs/
    pilot.tfvars                 ← values for pilot env
    staging.tfvars               ← values for future staging env
```

## Module structure

Single root, multiple `.tf` files for organization. Not split into reusable modules yet — premature for v1, can refactor when we want a second environment.

## Variables (`variables.tf`)

| Name | Type | Default | Description |
|---|---|---|---|
| `aws_region` | string | `us-east-1` | |
| `env_name` | string | — | `pilot` / `staging` / `prod` |
| `domain` | string | — | e.g. `hitl.newburypartners.com` |
| `domain_zone_id` | string | — | Route 53 hosted zone for parent domain |
| `db_instance_class` | string | `db.t4g.micro` | |
| `db_storage_gb` | number | `20` | |
| `redis_node_type` | string | `cache.t4g.micro` | |
| `api_task_cpu` | number | `512` | |
| `api_task_mem` | number | `1024` | |
| `worker_task_cpu` | number | `512` | |
| `worker_task_mem` | number | `1024` | |
| `image_tag` | string | `latest` | overridden by CI to git SHA |
| `ses_from_address` | string | — | e.g. `alerts@newburypartners.com` |

## Outputs (`outputs.tf`)

| Name | Used by |
|---|---|
| `db_endpoint` | secret `DATABASE_URL` |
| `redis_endpoint` | secret `REDIS_URL` |
| `sqs_main_url` | secret `SLA_TIMER_QUEUE_URL` |
| `sqs_dlq_arn` | CloudWatch alarm ref |
| `alb_dns_name` | Route 53 A-record (in TF) + diagnostic |
| `api_log_group_name` | for ad-hoc `aws logs tail` |
| `worker_log_group_name` | same |
| `secret_arn` | deploy script reads this to populate secrets |

## Backend (`backend.tf`)

S3 bucket for state, DynamoDB table for lock. One-time bootstrap script `infra/bootstrap_backend.sh` creates these (Terraform can't manage its own backend on first apply). Bucket has versioning + encryption + public-access-block.

## Resource details (selected)

### RDS
- Postgres 16, single-AZ for pilot (`multi_az = false`)
- Encryption at rest (default KMS key)
- Automated backup retention 7 days
- Point-in-time recovery enabled
- `db.t4g.micro` (1 vCPU, 1 GB)
- Subnet group: default VPC private subnets
- Security group: ingress 5432 from ECS task SG only
- Parameter group: `rds.force_ssl=1`, `log_statement=ddl`
- `apply_immediately = true` for pilot (downtime acceptable)

### ElastiCache Redis
- `cache.t4g.micro` single node
- No cluster mode, no replicas (v1)
- Security group: ingress 6379 from ECS task SG only
- Encryption in-transit + at-rest (using default KMS)

### ECS
- Fargate cluster, no EC2
- One service per task definition: `taa-api` and `taa-worker`
- API: desired_count=1 (later=2 for HA), behind ALB
- Worker: desired_count=1 (singleton — see Plan 05 risk note)
- Capacity providers: FARGATE only for v1 (FARGATE_SPOT later for cost)
- Task role: scoped IAM permissions (S3 read for nothing, SES SendEmail, SQS receive/delete on the SLA queue, SecretsManager GetSecretValue for the env secret, CloudWatch PutLogEvents)
- Execution role: ECR pull + Secrets Manager GetSecretValue (for env injection)

### ALB
- Internet-facing
- HTTPS-only (port 443); HTTP redirects to HTTPS
- TLS cert from ACM (DNS-validated)
- Target group: API task on port 8000, health check `/health` 200, interval 30s, healthy threshold 2

### SES
- Domain identity for `<domain>` (DKIM enabled, `MAIL FROM` subdomain `mail.<domain>`)
- SNS topic `taa-ses-events` subscribed to bounces + complaints
- Configuration set with reputation tracking
- Note: SES sandbox exit is a manual support ticket; document in Plan 12 runbook.

### Secrets Manager
- One secret per env: `taa/<env>/app` (JSON shape with all env vars)
- Rotated manually for v1; rotation policy is a Terraform comment for later

### CloudWatch
- Log groups (retention 30 days):
  - `/ecs/taa-api`
  - `/ecs/taa-worker`
- Dashboard `taa-<env>` with widgets:
  - API request count + 5xx rate (from ALB metrics)
  - ECS CPU + memory per service
  - RDS CPU + connections + free storage
  - SQS message count + age of oldest
  - SES bounce + complaint rates
- Alarms:
  - SQS DLQ count > 0 → SNS topic `taa-pager`
  - RDS storage <2 GB free → pager
  - ECS service unhealthy task > 0 → pager
  - SES bounce rate > 5% → pager

## Tests

Terraform doesn't have unit tests in the same sense, but:
- `terraform validate` in CI
- `terraform plan` against an empty state — manual review of expected resources
- `tflint` for style + AWS-provider best practices
- One smoke test: spin up an ephemeral env in a sandbox AWS account, `terraform destroy` after — only run pre-launch.

## Acceptance criteria

- [ ] `terraform fmt -check` clean
- [ ] `terraform validate` clean
- [ ] `tflint` clean
- [ ] `terraform plan -var-file=envs/pilot.tfvars` produces a clean plan with the expected resource list (~50 resources)
- [ ] `terraform apply -var-file=envs/pilot.tfvars` creates everything end-to-end in a fresh AWS account
- [ ] Second `terraform apply` shows zero diff (idempotent)
- [ ] `terraform destroy` cleanly removes everything (validated once in a sandbox account)
- [ ] `infra/README.md` walks Raviteja through bootstrap → apply → outputs

## Verification

```bash
cd infra
./bootstrap_backend.sh                            # one-time, creates S3 + DynamoDB
terraform init -backend-config=envs/pilot.s3.tfbackend
terraform fmt -check
terraform validate
tflint --recursive
terraform plan -var-file=envs/pilot.tfvars
# Review carefully
terraform apply -var-file=envs/pilot.tfvars
terraform output
```

## Out of scope

- Multi-region (one region for v1)
- VPC peering / PrivateLink
- AWS WAF
- Aurora Serverless (RDS Postgres for v1; ADR 001)
- IAM Identity Center (Raviteja's IAM admin user is good enough for pilot)
- Prod separation (pilot is the only env initially; staging added when there's a customer)

## Risks

- **Risk:** Terraform state corruption.
  **Mitigation:** S3 versioning + DynamoDB lock; manual state dump after every successful apply for first month.
- **Risk:** Cost surprise.
  **Mitigation:** AWS Budget alarm at $250/month set up via TF as part of this plan.
- **Risk:** SES sandbox limit blocks email send-out before sandbox exit is approved.
  **Mitigation:** request sandbox exit in parallel; document in Plan 12. Sending to verified emails works in sandbox so pilot can demo before exit.
