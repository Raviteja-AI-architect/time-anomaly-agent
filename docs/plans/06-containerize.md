# Plan 06 — Containerize

**Branch:** `feature/containerize`
**Effort:** 0.5 day
**Depends on:** Plan 05 (scheduler exists, so worker container has something to run)
**Unblocks:** Plan 07 (Terraform), Plan 11 (CI/CD), Plan 12 (deploy)
**Sub-agent:** `infra-architect` (new)

## Goal

Two Docker images and a `/health` endpoint:
- `taa-api` — runs `uvicorn src.api.app:app`
- `taa-worker` — runs `python -m src.worker.scheduler`

Both built from the same base image to share layers. ECS pulls these from ECR.

## Why now

Step C (deploy) requires images. Doing it now (still locally) means we test container startup / env-var loading / health-check semantics before AWS is in the picture.

## Files touched

**New:**
- `Dockerfile` — API
- `Dockerfile.worker` — worker (scheduler + future ad-hoc jobs)
- `.dockerignore`
- `docker-compose.prod.yml` — local validation of the prod containers
- `src/api/health.py` — `/health` endpoint
- `tests/unit/test_health_endpoint.py`

**Modified:**
- `src/api/app.py` — register the `/health` router

## Existing code to reuse

- `src/api/app.py` — FastAPI app instance
- `src/db/session.py::get_platform_session` — used by `/health` to verify DB connectivity

## /health endpoint shape

`GET /health` returns:

| Field | Value |
|---|---|
| status | `"ok"` or `"degraded"` |
| version | git short SHA (read from `GIT_SHA` env at build) |
| uptime_seconds | float |
| checks.db | `"ok"` if a `SELECT 1` succeeded within 1s, else `"fail"` |
| checks.redis | `"ok"` if PING succeeded within 1s, else `"fail"` (only after Plan 09) |

HTTP 200 if `status="ok"`, else HTTP 503 (so ALB marks task unhealthy and ECS replaces it).

No auth required. ALB target-group health-check uses this.

## Dockerfile (API)

Multi-stage:
```
Stage 1 (builder):
  python:3.11-slim
  install build deps (gcc for asyncpg)
  pip install --user -r requirements.txt

Stage 2 (runtime):
  python:3.11-slim
  copy --from=builder /root/.local /home/app/.local
  add non-root user 'app'
  copy src/ migrations/ alembic.ini
  ENV PATH=/home/app/.local/bin:$PATH
  USER app
  EXPOSE 8000
  HEALTHCHECK CMD curl -f http://localhost:8000/health || exit 1
  CMD ["uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
```

Image size target: <250 MB.

## Dockerfile.worker

Same builder stage; runtime CMD: `["python", "-m", "src.worker.scheduler"]`.

Worker has no HTTP listener; health is reported via Redis heartbeat (Plan 09) and CloudWatch logs.

## .dockerignore

```
.git
.venv
.env
.env.*
__pycache__
*.pyc
.pytest_cache
node_modules
web/node_modules
docs/
tests/
.cursor/
.claude/
*.md
.github/
```

## docker-compose.prod.yml

Local-only validation. Spins up postgres + localstack + the two prod containers. Used to verify image startup before pushing to ECR.

```yaml
services:
  postgres: ...                 (same as docker-compose.yml)
  localstack: ...
  api:
    build: { context: ., dockerfile: Dockerfile }
    env_file: .env.prod-local
    ports: ["8000:8000"]
    depends_on: [postgres]
  worker:
    build: { context: ., dockerfile: Dockerfile.worker }
    env_file: .env.prod-local
    depends_on: [postgres]
```

## Tests

**Unit:**
1. `test_health_returns_ok_when_db_reachable`
2. `test_health_returns_503_when_db_unreachable`
3. `test_health_includes_version_field`

**Integration (manual / smoke):**
4. `docker compose -f docker-compose.prod.yml up --build` — both containers start; `curl localhost:8000/health` returns `{status:"ok"}`.

## Acceptance criteria

- [ ] `docker build -f Dockerfile -t taa-api .` succeeds, image <250 MB
- [ ] `docker build -f Dockerfile.worker -t taa-worker .` succeeds
- [ ] `curl localhost:8000/health` returns 200 + correct JSON when DB is up
- [ ] Returns 503 when DB is down (`docker compose stop postgres`)
- [ ] Images run as non-root user
- [ ] No secrets baked into images (`docker history` clean)
- [ ] All tests green

## Verification

```bash
docker build -f Dockerfile -t taa-api .
docker build -f Dockerfile.worker -t taa-worker .
docker images | grep taa
docker compose -f docker-compose.prod.yml up --build
# In another terminal:
curl http://localhost:8000/health
```

## Out of scope

- Pushing to ECR — that's Plan 12 (deploy runbook).
- Multi-arch builds (linux/arm64 + linux/amd64) — Fargate is amd64; cross-build comes later if Graviton tasks are used.
- Image signing / SBOM — v1.5+.

## Risks

- **Risk:** asyncpg or other native deps fail to compile on slim base.
  **Mitigation:** keep `gcc` + `libpq-dev` in builder stage; remove in runtime stage.
- **Risk:** `alembic upgrade head` not run inside container ever — schema drift between local and ECS.
  **Mitigation:** Plan 12 includes a one-shot ECS task that runs `alembic upgrade head` before any task definition update.
