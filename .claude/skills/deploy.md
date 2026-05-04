---
name: deploy
description: Drive a production deployment to AWS. Builds and pushes Docker images, runs DB migrations as a one-shot ECS task, updates ECS services, waits for healthy targets, runs smoke checks. Reads docs/runbooks/deploy.md and follows it.
---

# /deploy

Production deployment, end-to-end. Used for the **first** deploy and any subsequent manual deploy. (Routine deploys after Plan 11 lands are auto-driven by GitHub Actions on push-to-main; this skill is for first-time and emergency manual deploys.)

## Usage

```
/deploy [--env pilot|staging] [--image-tag <git-sha>]
```

Defaults: `--env pilot`, `--image-tag` = current `git rev-parse --short HEAD` on `main`.

## Pre-flight (refuses to start if not satisfied)

- `git status` clean
- On `main` branch
- `pytest -x` green locally
- `aws sts get-caller-identity` returns the expected account (warns if not the prod account)
- `terraform plan` against the target env produces zero diff (infra in sync)
- All required secrets exist in Secrets Manager (`secret_arn` from `terraform output`)
- SES domain is verified (or sandbox exit approved)
- All Step C feature branches (06–13) merged

If any pre-flight fails: STOP, report the failed item, do not proceed.

## Steps

1. **Confirm with user** before any AWS-mutating action: "About to deploy commit `<SHA>` to env `<env>`. Affected services: taa-api, taa-worker. Migrations included: <list>. Proceed?" Wait for explicit "yes."

2. **Build images:**
   ```bash
   docker buildx build -f Dockerfile      -t <ecr-uri>/taa-api:<sha>    --push --platform linux/amd64 .
   docker buildx build -f Dockerfile.worker -t <ecr-uri>/taa-worker:<sha> --push --platform linux/amd64 .
   ```

3. **Migrate:**
   ```bash
   aws ecs run-task \
     --cluster taa-<env> \
     --task-definition taa-migrate \
     --launch-type FARGATE \
     --network-configuration awsvpcConfiguration=...
   ```
   Poll for task completion. If exit code != 0: STOP, dump task logs, do not proceed.

4. **Update task definitions** (rendered from Terraform; we just bump the image tag):
   ```bash
   aws ecs register-task-definition --cli-input-json file://<rendered-api-taskdef.json>
   aws ecs register-task-definition --cli-input-json file://<rendered-worker-taskdef.json>
   ```

5. **Roll services:**
   ```bash
   aws ecs update-service --cluster taa-<env> --service taa-api    --task-definition <new-arn> --force-new-deployment
   aws ecs update-service --cluster taa-<env> --service taa-worker --task-definition <new-arn> --force-new-deployment
   ```

6. **Wait for stability:**
   ```bash
   aws ecs wait services-stable --cluster taa-<env> --services taa-api taa-worker
   ```

7. **Smoke test:**
   ```bash
   curl -fsSL https://hitl.<domain>/health
   ```
   Assert response includes `"status":"ok"`.

8. **Sentry release tagging:**
   ```bash
   sentry-cli releases new taa@<sha>
   sentry-cli releases finalize taa@<sha>
   ```

9. **Tag git:**
   ```bash
   git tag -a deploy-<env>-<sha> -m "Deployed to <env> on $(date -u +%Y-%m-%dT%H:%M:%SZ)"
   git push origin deploy-<env>-<sha>
   ```

10. **Report.** Print:
    - Image tags pushed
    - Migrations applied (list of new alembic revisions)
    - Services updated (with old → new task def ARNs)
    - Health check status
    - Sentry release tag
    - Time taken
    - Any warnings encountered

## Rollback

If health check fails or the user calls "rollback":
```bash
aws ecs update-service --cluster taa-<env> --service taa-api    --task-definition <previous-arn>
aws ecs update-service --cluster taa-<env> --service taa-worker --task-definition <previous-arn>
aws ecs wait services-stable --cluster taa-<env> --services taa-api taa-worker
```
Note: migrations are NOT auto-rolled-back. If a migration broke things, see `docs/runbooks/rollback.md` for RDS point-in-time restore.

## Things this skill refuses to do

- Run a migration that has not been reviewed in a merged PR
- Deploy a tag that doesn't exist on `main`
- Apply Terraform from inside this skill (use `terraform apply` separately)
- Bypass the `confirm with user` step
- Deploy if the local working tree is dirty
- Deploy if `pytest -x` is red

## Related skills

- `/add-feature` — develop a feature.
- `/spec-review` — review before merge.
