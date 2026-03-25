"""
redis_client.py — Resilient Redis client for Blue Horizon.

Fixes for frequent circuit breaker trips:
  1. Raised threshold: 10 consecutive failures (was 5) before opening
  2. Raised timeout: 60s recovery window (was 30s)
  3. Sliding window decay: failure count resets after 120s of no errors
  4. Startup ping is non-fatal and does NOT count toward circuit breaker
  5. Reconnection on HALF-OPEN: rebuilds the connection pool before probing
  6. Higher socket timeout (10s) for remote Redis latency
  7. Separate slow-op warning (500ms) from error threshold
  8. Only ConnectionError/TimeoutError trip the breaker — ResponseError does not
"""

import json
import hashlib
import logging
import time
from typing import Any, Optional
from urllib.parse import urlparse

import redis.asyncio as aioredis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import (
    BusyLoadingError,
    ConnectionError as RedisConnectionError,
    RedisError,
    ResponseError,
    TimeoutError as RedisTimeoutError,
)

from config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


# ─── Circuit Breaker ──────────────────────────────────────────────────────────

class CircuitBreaker:
    """
    Improved circuit breaker with:
    - Higher threshold (10 failures)
    - Longer recovery timeout (60s)
    - Sliding window decay: failure count resets after 120s quiet period
    - Pool rebuild on HALF-OPEN probe
    """

    def __init__(self, threshold: int = 10, timeout: float = 60.0, decay_after: float = 120.0):
        self.threshold   = threshold
        self.timeout     = timeout
        self.decay_after = decay_after   # reset counter if no failures for this many seconds

        self._failures    = 0
        self._last_fail   = 0.0
        self._opened_at: Optional[float] = None
        self._state       = "CLOSED"

    @property
    def state(self) -> str:
        return self._state

    @property
    def is_open(self) -> bool:
        if self._state == "OPEN":
            elapsed = time.monotonic() - self._opened_at
            if elapsed >= self.timeout:
                self._state = "HALF-OPEN"
                logger.info(
                    f"Redis circuit breaker → HALF-OPEN "
                    f"(was open for {elapsed:.0f}s, probing now)"
                )
                return False
            return True
        return False

    def record_success(self):
        if self._state in ("HALF-OPEN", "OPEN"):
            logger.info("Redis circuit breaker → CLOSED ✓")
        self._failures  = 0
        self._last_fail = 0.0
        self._state     = "CLOSED"
        self._opened_at = None

    def record_failure(self):
        now = time.monotonic()

        # Sliding window: if last failure was long ago, reset counter
        if self._last_fail > 0 and (now - self._last_fail) > self.decay_after:
            logger.info(
                f"Redis circuit breaker: resetting failure count "
                f"({self._failures} failures, last was {now - self._last_fail:.0f}s ago)"
            )
            self._failures = 0

        self._failures  += 1
        self._last_fail  = now

        if self._failures >= self.threshold and self._state != "OPEN":
            logger.error(
                f"Redis circuit breaker → OPEN after {self._failures} failures. "
                f"Will probe again in {self.timeout:.0f}s. "
                f"Check REDIS_URL in .env."
            )
            self._state     = "OPEN"
            self._opened_at = now
        elif self._failures > 1:
            logger.warning(
                f"Redis failure #{self._failures}/{self.threshold} "
                f"(circuit opens at {self.threshold})"
            )


_circuit_breaker = CircuitBreaker(
    threshold   = 10,     # 10 consecutive failures before opening
    timeout     = 60.0,   # 60s before probing again
    decay_after = 120.0,  # reset failure count after 120s quiet period
)


# ─── Connection Pool ──────────────────────────────────────────────────────────

_pool:         Optional[aioredis.ConnectionPool] = None
_redis_client: Optional[aioredis.Redis]          = None


def _build_pool() -> aioredis.ConnectionPool:
    """Build a connection pool optimised for remote Redis (Redis Cloud / non-local)."""
    retry = Retry(
        ExponentialBackoff(cap=3.0, base=0.2),
        retries=3,
    )

    is_tls = settings.redis_url.startswith("rediss://")

    kwargs: dict = dict(
        max_connections          = settings.redis_max_connections,
        socket_timeout           = 10.0,   # higher than default — remote Redis has latency
        socket_connect_timeout   = 5.0,
        socket_keepalive         = True,
        retry                    = retry,
        retry_on_error           = [RedisConnectionError, RedisTimeoutError, BusyLoadingError],
        retry_on_timeout         = True,
        health_check_interval    = 30,
        decode_responses         = True,
    )

    if settings.redis_password:
        kwargs["password"] = settings.redis_password

    pool = aioredis.ConnectionPool.from_url(settings.redis_url, **kwargs)
    logger.info(
        f"Redis pool created — host={urlparse(settings.redis_url).hostname} "
        f"tls={'yes' if is_tls else 'no'} "
        f"max_conn={settings.redis_max_connections}"
    )
    return pool


async def _rebuild_client():
    """Rebuild the connection pool and client — called on HALF-OPEN probe."""
    global _pool, _redis_client
    try:
        if _redis_client:
            await _redis_client.aclose()
        if _pool:
            await _pool.aclose()
    except Exception:
        pass
    _pool         = _build_pool()
    _redis_client = aioredis.Redis(connection_pool=_pool)
    logger.info("Redis connection pool rebuilt.")


async def get_redis() -> aioredis.Redis:
    """Return the singleton Redis client, creating it on first call."""
    global _pool, _redis_client
    if _redis_client is None:
        _pool         = _build_pool()
        _redis_client = aioredis.Redis(connection_pool=_pool)

        # Startup ping — non-fatal, does NOT trip the circuit breaker
        try:
            await _redis_client.ping()
            logger.info("Redis connection verified ✓")
        except RedisError as e:
            logger.warning(
                f"Redis ping failed at startup: {e}\n"
                f"  → App will run without caching until Redis is reachable.\n"
                f"  → Fix REDIS_URL in .env (use redis:// not rediss:// if no TLS)."
            )
            # Do NOT record_failure() here — startup unreachability shouldn't
            # pre-trip the circuit breaker before any real requests are served.
    return _redis_client


async def close_redis():
    """Gracefully close all pooled connections."""
    global _pool, _redis_client
    if _redis_client:
        await _redis_client.aclose()
        _redis_client = None
    if _pool:
        await _pool.aclose()
        _pool = None
    logger.info("Redis connections closed.")


# ─── Safe Command Wrapper ─────────────────────────────────────────────────────

async def _safe_execute(coro, *, label: str = "redis_op") -> Optional[Any]:
    """
    Execute a Redis coroutine with circuit breaker + hard timeout.
    Returns None immediately if Redis is unavailable — never blocks the request.
    """
    if _circuit_breaker.is_open:
        logger.debug(f"Circuit OPEN — skipping {label}")
        return None

    # Rebuild pool on HALF-OPEN probe
    if _circuit_breaker.state == "HALF-OPEN":
        await _rebuild_client()

    t0 = time.monotonic()
    try:
        import asyncio
        # Hard 3s timeout — Redis must respond within this window
        # or we treat it as a cache miss and continue without blocking
        result     = await asyncio.wait_for(coro, timeout=3.0)
        elapsed_ms = (time.monotonic() - t0) * 1000
        _circuit_breaker.record_success()

        if elapsed_ms > 500:
            logger.warning(f"Slow Redis [{label}]: {elapsed_ms:.0f}ms")
        else:
            logger.debug(f"Redis [{label}]: {elapsed_ms:.0f}ms")
        return result

    except asyncio.TimeoutError:
        elapsed_ms = (time.monotonic() - t0) * 1000
        _circuit_breaker.record_failure()
        logger.warning(f"Redis timeout [{label}] ({elapsed_ms:.0f}ms) — treating as cache miss")
        return None

    except (RedisConnectionError, RedisTimeoutError) as e:
        elapsed_ms = (time.monotonic() - t0) * 1000
        _circuit_breaker.record_failure()
        logger.warning(f"Redis connection error [{label}] ({elapsed_ms:.0f}ms): {e}")
        return None

    except ResponseError as e:
        logger.error(f"Redis response error [{label}]: {e}")
        return None

    except RedisError as e:
        _circuit_breaker.record_failure()
        logger.error(f"Redis error [{label}]: {e}")
        return None


# ─── Cache Key Helpers ────────────────────────────────────────────────────────

def make_cache_key(namespace: str, *args) -> str:
    raw    = ":".join(str(a) for a in args)
    digest = hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()[:10]
    return f"blue_horizon:{namespace}:{digest}"


def availability_key(check_in: str, check_out: str, room_type: Optional[str], guests: int) -> str:
    return make_cache_key("availability", check_in, check_out, room_type or "any", guests)

def nlp_query_key(query: str) -> str:
    return make_cache_key("nlp", query.strip().lower())

def vector_search_key(query: str, top_k: int, category: Optional[str]) -> str:
    return make_cache_key("vsearch", query.strip().lower(), top_k, category or "all")


# ─── Core Cache Operations ────────────────────────────────────────────────────

async def cache_get(key: str) -> Optional[Any]:
    client = await get_redis()
    raw    = await _safe_execute(client.get(key), label=f"GET {key[:40]}")
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


async def cache_set(key: str, value: Any, ttl: Optional[int] = None) -> bool:
    client  = await get_redis()
    ttl     = ttl or settings.redis_ttl_seconds
    payload = json.dumps(value, default=str)
    result  = await _safe_execute(client.setex(key, ttl, payload), label=f"SET {key[:40]}")
    return result is not None


async def cache_delete(key: str) -> bool:
    client = await get_redis()
    result = await _safe_execute(client.delete(key), label=f"DEL {key[:40]}")
    return result is not None


async def cache_mget(keys: list[str]) -> dict[str, Any]:
    if not keys:
        return {}
    client = await get_redis()
    values = await _safe_execute(client.mget(*keys), label=f"MGET x{len(keys)}")
    if not values:
        return {}
    result = {}
    for key, raw in zip(keys, values):
        if raw is not None:
            try:
                result[key] = json.loads(raw)
            except json.JSONDecodeError:
                pass
    return result


async def cache_invalidate_pattern(pattern: str) -> int:
    client = await get_redis()
    if _circuit_breaker.is_open:
        return 0
    try:
        keys = [k async for k in client.scan_iter(match=pattern, count=100)]
        if not keys:
            return 0
        deleted = 0
        for i in range(0, len(keys), 100):
            batch = keys[i:i + 100]
            async with client.pipeline(transaction=False) as pipe:
                for k in batch:
                    pipe.delete(k)
                results = await pipe.execute()
            deleted += sum(r for r in results if r)
        _circuit_breaker.record_success()
        logger.info(f"Invalidated {deleted}/{len(keys)} keys matching '{pattern}'")
        return deleted
    except RedisError as e:
        _circuit_breaker.record_failure()
        logger.warning(f"Pattern invalidation error '{pattern}': {e}")
        return 0


# ─── Session Storage ──────────────────────────────────────────────────────────

async def session_append(session_id: str, role: str, content: str):
    import asyncio
    client = await get_redis()
    key    = f"blue_horizon:session:{session_id}"
    entry  = json.dumps({"role": role, "content": content})

    async def _pipeline():
        async with client.pipeline(transaction=True) as pipe:
            pipe.rpush(key, entry)
            pipe.expire(key, settings.redis_session_ttl)
            return await pipe.execute()

    try:
        await asyncio.wait_for(_pipeline(), timeout=3.0)
    except asyncio.TimeoutError:
        logger.warning(f"session_append timeout — session history not saved for {session_id[:8]}")
    except Exception as e:
        logger.warning(f"session_append error: {e}")


async def session_get(session_id: str) -> list:
    import asyncio
    client   = await get_redis()
    key      = f"blue_horizon:session:{session_id}"
    try:
        raw_list = await asyncio.wait_for(
            client.lrange(key, 0, -1),
            timeout=3.0,
        )
    except asyncio.TimeoutError:
        logger.warning(f"session_get timeout for {session_id[:8]} — returning empty history")
        return []
    except Exception as e:
        logger.warning(f"session_get error: {e}")
        return []

    result = []
    for raw in (raw_list or []):
        try:
            result.append(json.loads(raw))
        except json.JSONDecodeError:
            pass
    return result


async def session_clear(session_id: str):
    client = await get_redis()
    await _safe_execute(
        client.delete(f"blue_horizon:session:{session_id}"),
        label=f"SESSION CLEAR {session_id[:16]}"
    )


# ─── Health ───────────────────────────────────────────────────────────────────

async def redis_health() -> dict:
    if _circuit_breaker.is_open:
        return {
            "status":          "circuit_open",
            "circuit_breaker": "OPEN",
            "failures":        _circuit_breaker._failures,
            "open_for_s":      round(time.monotonic() - (_circuit_breaker._opened_at or 0), 1),
        }
    client = await get_redis()
    t0 = time.monotonic()
    try:
        await client.ping()
        latency_ms = round((time.monotonic() - t0) * 1000, 2)
        info       = await client.info("memory")
        return {
            "status":             "ok",
            "latency_ms":         latency_ms,
            "circuit_breaker":    _circuit_breaker.state,
            "failure_count":      _circuit_breaker._failures,
            "used_memory_human":  info.get("used_memory_human", "n/a"),
        }
    except RedisError as e:
        return {"status": "error", "detail": str(e)}
