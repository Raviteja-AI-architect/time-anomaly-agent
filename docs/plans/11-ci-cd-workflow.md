# Plan 11 — CI/CD via GitHub Actions

**Branch:** `feature/ci-cd`
**Effort:** 0.5 day
**Depends on:** Plans 06 (containerize), 07 (Terraform — for ECR repo + ECS service names)
**Unblocks:** zero-touch deploys
**Sub-agent:** `infra-architect`

## Goal

Two GitHub Actions workflows:

1. **`ci.yml`** — runs on every PR. Lints, type-checks, runs migrations, runs full test suite, runs `terraform validate`, blocks merge if red.
2. **`deploy.yml`** — runs on push to `main`. Builds + pushes Docker images to ECR, runs alembic upgrade in a one-shot ECS task, updates ECS task definitions to the new image tag, waits for healthy targets.

GitHub branch protection on `main`: require CI green, require PR review (you can self-approve for solo work but the click is forced).

## Why now

This is the loop close. Without it, every deploy is `ssh + docker push + edit task def`, error-prone.

## Files touched

**New:**
- `.github/workflows/ci.yml`
- `.github/workflows/deploy.yml`
- `.github/CODEOWNERS` — `* @ravitejas-newbury` (placeholder)
- `.github/pull_request_template.md` — checklist mirroring CLAUDE.md hard rules
- `docs/runbooks/branch-protection.md` — how to configure GitHub UI

**Modified:**
- `README.md` — badge for CI status

## CI workflow shape (`ci.yml`)

```yaml
on:
  pull_request:
    branches: [main]

jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - checkout
      - setup-python 3.11
      - pip install -r requirements-dev.txt
      - ruff check .
      - ruff format --check .
      - mypy src

  test:
    runs-on: ubuntu-latest
    services:
      postgres: { image: postgres:16, env: { ... }, ports: ["5432:5432"] }
      redis:    { image: redis:7,    ports: ["6379:6379"] }
    steps:
      - checkout
      - setup-python 3.11
      - pip install ...
      - alembic upgrade head
      - alembic check
      - alembic downgrade base && alembic upgrade head    # reversibility smoke
      - pytest -x --cov=src --cov-report=xml
      - upload-artifact coverage.xml

  terraform:
    runs-on: ubuntu-latest
    steps:
      - checkout
      - setup-terraform 1.6.x
      - cd infra
      - terraform fmt -check
      - terraform validate
      - tflint --recursive

  web:
    runs-on: ubuntu-latest
    steps:
      - checkout
      - setup-node 20
      - cd web
      - npm ci
      - npm run build
      - npm test (when tests added — placeholder for now)
```

All four jobs must pass for green.

## Deploy workflow shape (`deploy.yml`)

```yaml
on:
  push:
    branches: [main]

env:
  AWS_REGION: us-east-1
  ENV_NAME: pilot

jobs:
  build_and_push:
    runs-on: ubuntu-latest
    permissions: { id-token: write, contents: read }      # OIDC to AWS
    outputs:
      image_tag: ${{ steps.tag.outputs.tag }}
    steps:
      - checkout
      - configure-aws-credentials (OIDC role assume)
      - login-ecr
      - tag = git short SHA
      - docker buildx build -f Dockerfile -t taa-api:tag --push
      - docker buildx build -f Dockerfile.worker -t taa-worker:tag --push

  migrate:
    needs: build_and_push
    runs-on: ubuntu-latest
    permissions: { id-token: write, contents: read }
    steps:
      - aws ecs run-task --task-definition taa-migrate
        --launch-type FARGATE --network-configuration ...
        --overrides '{"containerOverrides":[{"name":"migrate","command":["alembic","upgrade","head"]}]}'
      - poll for task completion; fail job on non-zero exit

  deploy_api:
    needs: migrate
    runs-on: ubuntu-latest
    steps:
      - aws ecs update-service --cluster taa-pilot --service taa-api
                                --force-new-deployment
                                --task-definition taa-api:NEW_IMAGE
      - aws ecs wait services-stable

  deploy_worker:
    needs: migrate
    runs-on: ubuntu-latest
    steps:
      - aws ecs update-service --cluster taa-pilot --service taa-worker
                                --force-new-deployment
      - aws ecs wait services-stable

  smoke:
    needs: [deploy_api, deploy_worker]
    runs-on: ubuntu-latest
    steps:
      - curl -fsSL https://hitl.<domain>/health
      - assert response.status == "ok"
```

OIDC: GitHub Actions assumes an AWS role via OIDC federation — no static AWS keys in GitHub Secrets. Role configured by Terraform (Plan 07).

## Branch protection (`docs/runbooks/branch-protection.md`)

Manual one-time setup in GitHub UI per `main`:
- Require pull request before merging
- Require approvals: 1 (Raviteja approves own PRs after re-reading; in practice, the discipline is the second pass)
- Dismiss stale reviews on push
- Require status checks: `lint`, `test`, `terraform`, `web`
- Require branches up-to-date before merging
- Require linear history (squash-merge only)
- Do not allow bypassing the above settings (even admins)

## Pull request template

Checklist mirrors CLAUDE.md Definition-of-Done:
- [ ] Failing test was written first
- [ ] Tests pass locally
- [ ] No `print()`
- [ ] Type hints on public functions
- [ ] If touching DB: migration written, reversible
- [ ] If multi-tenant table: RLS isolation test added
- [ ] Updated `docs/v1-pilot-todos.md`
- [ ] Updated relevant `docs/plans/NN-*.md` if behavior diverged from spec

## Tests

CI workflow itself isn't unit-tested per se; it's validated by:
- `act` (local GH Actions runner) for the lint job
- First real PR runs end-to-end

## Acceptance criteria

- [ ] CI workflow runs green on a no-op PR
- [ ] Deploy workflow runs green on the first real `main` push
- [ ] OIDC role assumes correctly (no AWS keys leaked)
- [ ] Branch protection enforced (test by pushing direct to main → blocked)
- [ ] PR template appears on new PRs
- [ ] CI badge in README turns green

## Verification

```bash
# Locally test CI lint job
act -j lint

# Live: open a one-line README PR; watch all four CI jobs go green
```

## Out of scope

- Preview environments per PR (v2)
- Blue/green deploy with explicit traffic shift (rolling update is enough for pilot)
- Canary deploys (v2)
- Auto-rollback on health failure — ECS does this automatically when new task fails health check; we rely on that.

## Risks

- **Risk:** OIDC misconfig leaks AWS access.
  **Mitigation:** role trust policy scoped to specific repo + branch; least-privilege IAM (only ECR + ECS + a few S3 reads).
- **Risk:** Long-running migrations block deploy.
  **Mitigation:** migrations are kept additive + reversible (CLAUDE.md rule). Long backfills go in separate operational scripts, never in alembic migrations.
- **Risk:** Squash-merge loses commit-level history.
  **Mitigation:** acceptable trade — feature branches keep their commits in the PR for archaeology.
