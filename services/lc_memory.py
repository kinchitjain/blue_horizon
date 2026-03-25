"""
lc_memory.py — Async chat memory backed by Redis for Blue Horizon.

All operations have hard asyncio timeouts so a slow/unreachable Redis
never blocks the agent pipeline. On any failure the operation is
silently skipped — the app runs without session history rather than hanging.
"""

import asyncio
import json
import logging
from langchain_core.messages import HumanMessage, AIMessage, BaseMessage
from redis_client import get_redis, _circuit_breaker
from config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

MEMORY_WINDOW_SIZE = 10
SESSION_PREFIX     = "blue_horizon:chat:"
REDIS_OP_TIMEOUT   = 3.0   # max seconds any Redis op may take before we skip it


def _session_key(session_id: str) -> str:
    return f"{SESSION_PREFIX}{session_id}"


async def _safe_redis(coro, *, label: str, default=None):
    """
    Run a Redis coroutine with a hard timeout.
    Returns `default` on timeout, connection error, or open circuit.
    Never raises — callers always get a usable value back.
    """
    if _circuit_breaker.is_open:
        logger.debug(f"Memory: circuit open — skipping {label}")
        return default
    try:
        return await asyncio.wait_for(coro, timeout=REDIS_OP_TIMEOUT)
    except asyncio.TimeoutError:
        logger.warning(f"Memory: Redis timeout [{label}] after {REDIS_OP_TIMEOUT}s — skipping")
        return default
    except Exception as e:
        logger.warning(f"Memory: Redis error [{label}]: {e}")
        return default


async def append_message(session_id: str, role: str, content: str):
    """Append a single message to the session history list in Redis."""
    client = await get_redis()
    key    = _session_key(session_id)
    entry  = json.dumps({"role": role, "content": content})

    async def _pipeline():
        async with client.pipeline(transaction=True) as pipe:
            pipe.rpush(key, entry)
            pipe.expire(key, settings.redis_session_ttl)
            return await pipe.execute()

    await _safe_redis(_pipeline(), label=f"append {session_id[:8]}")


async def get_windowed_history(session_id: str) -> list[BaseMessage]:
    """
    Return the last MEMORY_WINDOW_SIZE turn-pairs as LangChain BaseMessage objects.
    Returns an empty list if Redis is unavailable — agent still works, just no history.
    """
    client   = await get_redis()
    key      = _session_key(session_id)
    max_msgs = MEMORY_WINDOW_SIZE * 2

    raw_list = await _safe_redis(
        client.lrange(key, -max_msgs, -1),
        label=f"get_history {session_id[:8]}",
        default=[],
    )

    messages: list[BaseMessage] = []
    for raw in (raw_list or []):
        try:
            entry = json.loads(raw)
            if entry["role"] == "user":
                messages.append(HumanMessage(content=entry["content"]))
            elif entry["role"] == "assistant":
                messages.append(AIMessage(content=entry["content"]))
        except Exception:
            pass
    return messages


async def seed_history(session_id: str, history: list[dict]):
    """
    Overwrite session history with a client-provided list.
    Silently skips if Redis is unavailable.
    """
    client = await get_redis()
    key    = _session_key(session_id)

    async def _seed():
        async with client.pipeline(transaction=True) as pipe:
            pipe.delete(key)
            for msg in history:
                entry = json.dumps({"role": msg["role"], "content": msg["content"]})
                pipe.rpush(key, entry)
            pipe.expire(key, settings.redis_session_ttl)
            return await pipe.execute()

    await _safe_redis(_seed(), label=f"seed {session_id[:8]}")


async def clear_history(session_id: str):
    """Delete all chat history for a session."""
    client = await get_redis()
    await _safe_redis(
        client.delete(_session_key(session_id)),
        label=f"clear {session_id[:8]}",
    )
    logger.info(f"Chat history cleared for session {session_id[:8]}")


def build_memory(session_id: str):
    """Kept for backward compatibility."""
    return session_id
