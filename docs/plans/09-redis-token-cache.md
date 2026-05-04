# Plan 09 — Redis token cache

**Branch:** `feature/redis-token-cache`
**Effort:** 0.5 day
**Depends on:** Plan 07 (ElastiCache exists)
**Unblocks:** safe multi-replica deployment of API + worker
**Sub-agent:** `gateway-builder` (Bullhorn auth lives here)

## Goal

Replace the in-process `BhRestToken` cache in `src/bullhorn/auth.py` with a Redis-backed shared cache. Both API and worker tasks share the same Redis, so token refreshes happen at most once per tenant per TTL window across the whole fleet.

## Why now

ADR 003. Doing it before going multi-replica avoids subtle bugs.

## Files touched

**New:**
- `src/cache/__init__.py`
- `src/cache/redis_client.py` — shared Redis client wrapper (async, connection-pooled)
- `tests/unit/test_redis_client.py`
- `tests/integration/test_bullhorn_auth_with_redis.py` — uses fakeredis

**Modified:**
- `src/bullhorn/auth.py` — replace in-process dict with Redis-backed cache. Public API (`get_bh_session`) unchanged.
- `pyproject.toml` — add `redis>=5.0` (with asyncio support) and `fakeredis>=2.0` for tests

## Existing code to reuse

| Element | File | Role |
|---|---|---|
| `get_bh_session(tenant_id, db)` | `src/bullhorn/auth.py` | Refactor target. Public signature stays identical. |
| `bullhorn_credentials` table | `migrations/versions/005_*.py` | Durable encrypted token store; not changed. |

## Cache key shape

```
key:    taa:bh_session:<tenant_id>
value:  JSON {
          bh_rest_token: "...",
          rest_url: "https://restNN.bullhornstaffing.com/...",
          expires_at: <unix_ts>
        }
ttl:    expires_at - now() - 60s   (refresh 60s before expiry)
```

If two replicas miss simultaneously, both will try to refresh — that's fine, last write wins, only ~one wasted refresh. Optional: SETNX + lock with TTL 30s to serialize. **Decision: skip the lock for v1**, accept very rare double-refresh as cheaper than the lock complexity.

## Connection management

```python
# src/cache/redis_client.py

_pool: redis.asyncio.Redis | None = None

async def get_redis() -> redis.asyncio.Redis:
    global _pool
    if _pool is None:
        _pool = redis.asyncio.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            max_connections=20,
            socket_keepalive=True,
        )
    return _pool

async def close_redis() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None
```

Hooked into FastAPI lifespan + scheduler shutdown.

## Tests

**Unit (using fakeredis):**
1. `test_get_bh_session_first_call_fetches_and_caches`
2. `test_get_bh_session_second_call_within_ttl_uses_cache`
3. `test_get_bh_session_after_ttl_refreshes`
4. `test_get_bh_session_handles_redis_unavailable_falls_back_to_cold_fetch`
5. `test_get_bh_session_per_tenant_isolation` (tenant A's cache miss doesn't affect tenant B's hit)
6. `test_redis_client_singleton_returns_same_pool`

**Integration:**
7. `test_bullhorn_auth_in_two_processes_shares_cache` — use real Redis container, simulate two callers, assert only one Bullhorn refresh happens.

## Acceptance criteria

- [ ] All 7 tests green
- [ ] `redis` library added; `fakeredis` for test deps only
- [ ] `src/bullhorn/auth.py` no longer has a module-level dict cache
- [ ] If `REDIS_URL` is unset (local dev), falls back to in-process dict with a warning log
- [ ] FastAPI app lifespan opens + closes the Redis pool cleanly
- [ ] Scheduler opens + closes Redis on startup/shutdown

## Verification

```bash
pytest -x tests/unit/test_redis_client.py tests/integration/test_bullhorn_auth_with_redis.py

# Local manual against docker-compose redis
docker compose up -d redis
REDIS_URL=redis://localhost:6379 python -c "
import asyncio
from src.bullhorn.auth import get_bh_session
# call twice for same tenant; observe second is fast/cached
"
```

## Out of scope

- Caching anything other than `BhRestToken` for v1 (rate-limit counters added in v1.1 if Bullhorn returns rate-limit headers we want to honor).
- Redis-backed session store for the React dashboard JWTs (JWTs are stateless).
- Cluster mode Redis.

## Risks

- **Risk:** Redis outage breaks sync.
  **Mitigation:** fallback path: if Redis call raises, log + bypass cache + go directly to DB-backed credentials. Sync slows down, doesn't fail.
- **Risk:** Token leaks via Redis if Redis is somehow exposed.
  **Mitigation:** Redis is in private subnet + SG-restricted to ECS tasks; encryption in-transit + at-rest. Token TTL ~10 min limits blast radius.
