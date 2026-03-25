"""
fastapi_layer.py — FastAPI orchestration layer for Blue Horizon.

This is the layer that sits between the FastAPI router and LangChain.
It is responsible for everything that should happen at the HTTP layer
before LangChain is invoked — and for decisions that can be made
without LangChain at all.

Responsibilities (in pipeline order):
  1. INPUT SANITISATION   — strip dangerous characters, truncate, normalise
  2. RATE LIMITING        — per-session request counter in Redis
  3. FULL RESPONSE CACHE  — exact-match cache on (session_id, message)
  4. TRIAGE               — classify into fast / agent path (no AI call)
  5. FAST PATH: GREETING  — templated reply with zero AI calls
  6. FAST PATH: FAQ       — vector search only, no LangChain
  7. FAST PATH: BOOKING   — availability DB query only, no LangChain
  8. AGENT PATH           — delegate to LangChain AgentExecutor
  9. RESPONSE ENRICHMENT  — add route metadata, latency, request_id
 10. RESPONSE CACHE WRITE — store result keyed by (session_id, message)

Why this layer exists:
  Without it, 100% of requests hit LangChain regardless of complexity.
  With it, trivial requests (greetings, cached queries, simple FAQs) are
  resolved in milliseconds without spending any API tokens.

Typical cost reduction:
  Greetings          → 0 Claude calls  (was 2+)
  Cached FAQ         → 0 Claude calls  (was 2+)
  Simple FAQ         → 0 Claude calls, 1 vector search  (was 2+)
  Booking date query → 0 Claude calls, 1 DB query  (was 2+)
  Complex query      → Full LangChain as before
"""

import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from redis_client import cache_get, cache_set, get_redis
from services.vector_search import vector_search
from services.request_triage import triage, TriageRoute
from sql_loader import Q
from config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# ─── Constants ────────────────────────────────────────────────────────────────

RESPONSE_CACHE_TTL    = 300    # Cache full responses 5 min
RATE_LIMIT_WINDOW     = 60     # 1-minute sliding window
RATE_LIMIT_MAX        = 30     # Max 30 requests per session per minute

GREETING_RESPONSES = {
    "greeting": (
        "Good day! I'm Aria, your Blue Horizon concierge. "
        "I can help you with room availability, hotel amenities, dining, spa, "
        "and any aspect of your stay. How may I assist you?"
    ),
    "thanks": (
        "You're most welcome! Is there anything else I can help you with today?"
    ),
    "bye": (
        "Thank you for choosing Blue Horizon. We look forward to welcoming you. "
        "Do not hesitate to reach out if you need anything at all!"
    ),
    "safety_guard": (
        "I'm here to help with your Blue Horizon stay — room bookings, amenities, "
        "dining, and anything else you need. How may I assist you today?"
    ),
}

_BYE_RE  = re.compile(r"\b(bye|goodbye|see\s+you|farewell)\b", re.IGNORECASE)
_THANKS_RE = re.compile(r"\b(thanks?|thank\s+you|cheers)\b", re.IGNORECASE)


# ─── Result model ─────────────────────────────────────────────────────────────

@dataclass
class LayerResult:
    response: str
    intent: str
    route: str                          # which path handled this request
    triage_pattern: str = ""            # which triage rule fired
    triage_confidence: float = 0.0
    agent_steps: list = field(default_factory=list)
    iterations: int = 0
    total_duration_ms: float = 0.0
    request_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    cached: bool = False


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _sanitise(message: str) -> str:
    """Strip control characters and normalise whitespace."""
    msg = re.sub(r"[\x00-\x1f\x7f]", " ", message)
    msg = re.sub(r"\s+", " ", msg).strip()
    return msg[:1000]  # hard truncation


def _response_cache_key(session_id: str, message: str) -> str:
    digest = hashlib.md5(message.lower().strip().encode(), usedforsecurity=False).hexdigest()[:12]
    return f"blue_horizon:resp:{session_id[:16]}:{digest}"


async def _check_rate_limit(session_id: str) -> bool:
    """
    Sliding window rate limit: max RATE_LIMIT_MAX requests per RATE_LIMIT_WINDOW seconds.
    Returns True if the request is allowed, False if rate-limited.
    """
    try:
        client = await get_redis()
        key = f"blue_horizon:rl:{session_id[:16]}"
        count = await client.incr(key)
        if count == 1:
            await client.expire(key, RATE_LIMIT_WINDOW)
        return count <= RATE_LIMIT_MAX
    except Exception as e:
        logger.warning(f"Rate limit check failed (allowing): {e}")
        return True  # fail open — never block a request due to Redis error


def _greeting_response(message: str, pattern: str) -> str:
    if pattern == "safety_guard":
        return GREETING_RESPONSES["safety_guard"]
    if _BYE_RE.search(message):
        return GREETING_RESPONSES["bye"]
    if _THANKS_RE.search(message):
        return GREETING_RESPONSES["thanks"]
    return GREETING_RESPONSES["greeting"]


async def _handle_simple_faq(message: str) -> Optional[str]:
    """
    Run vector search and synthesise a brief answer inline.
    No LangChain, no Claude call — just retrieval + template.
    """
    try:
        results = await vector_search(query=message, top_k=2)
        if not results:
            return None
        # Build a structured but friendly response from the top result
        top = results[0]
        content = top.content.strip()
        category = (top.category or "hotel information").replace("_", " ").title()
        return (
            f"Here's what I found regarding {category.lower()}:\n\n"
            f"{content}"
            + (
                f"\n\nFor further details, our front desk team is available 24/7."
                if len(content) < 200
                else ""
            )
        )
    except Exception as e:
        logger.warning(f"Simple FAQ vector search failed: {e}")
        return None


async def _handle_simple_booking(message: str, db: AsyncSession) -> Optional[str]:
    """
    Parse dates from the message and run an availability check directly.
    No LangChain, no Claude call — just a DB query + template.
    """
    import re
    from datetime import date, timedelta

    # Extract ISO or relative dates
    today = date.today()
    iso_dates = re.findall(r"\d{4}-\d{2}-\d{2}", message)

    if len(iso_dates) >= 2:
        try:
            check_in  = date.fromisoformat(iso_dates[0])
            check_out = date.fromisoformat(iso_dates[1])
        except ValueError:
            return None
    elif "tonight" in message.lower() or "today" in message.lower():
        check_in  = today
        check_out = today + timedelta(days=1)
    elif "tomorrow" in message.lower():
        check_in  = today + timedelta(days=1)
        check_out = today + timedelta(days=2)
    elif "this weekend" in message.lower():
        days_to_saturday = (5 - today.weekday()) % 7 or 7
        check_in  = today + timedelta(days=days_to_saturday)
        check_out = check_in + timedelta(days=2)
    elif "next week" in message.lower():
        check_in  = today + timedelta(days=7)
        check_out = check_in + timedelta(days=1)
    else:
        return None  # Can't parse dates — escalate to agent

    if check_out <= check_in or check_in < today:
        return None

    nights = (check_out - check_in).days

    try:
        result = await db.execute(
            Q("bookings/get_available_rooms"),
            {"check_in": check_in, "check_out": check_out,
             "room_type": None, "guests": 1, "nights": nights},
        )
        rows = result.mappings().all()

        if not rows:
            return (
                f"I'm afraid we have no availability for "
                f"{check_in.strftime('%d %b')} – {check_out.strftime('%d %b')}. "
                f"Please try different dates or contact our reservations team."
            )

        lines = [
            f"We have **{len(rows)} room{'s' if len(rows) > 1 else ''}** available "
            f"from **{check_in.strftime('%d %b')}** to **{check_out.strftime('%d %b')}** "
            f"({nights} night{'s' if nights > 1 else ''}):\n"
        ]
        for row in rows[:4]:
            amenities = ", ".join((row["amenities"] or [])[:3])
            lines.append(
                f"• **{row['room_type'].title()} – Room {row['room_number']}** "
                f"${row['price_per_night']:.0f}/night "
                f"(Total: ${float(row['total_price']):.0f})"
                + (f" — {amenities}" if amenities else "")
            )
        if len(rows) > 4:
            lines.append(f"_…and {len(rows) - 4} more option(s)._")
        lines.append("\nWould you like to make a reservation?")
        return "\n".join(lines)

    except Exception as e:
        logger.warning(f"Simple booking DB query failed: {e}")
        return None


# ─── Main pipeline ────────────────────────────────────────────────────────────

async def process_request(
    message: str,
    session_id: str,
    history: list[dict],
    db: AsyncSession,
    agent_fn,              # callable: (message, history, db, session_id) → AgentResult
) -> LayerResult:
    """
    Full FastAPI orchestration pipeline.

    Args:
        message:    Raw guest message.
        session_id: Guest session ID.
        history:    Conversation history from Redis or client.
        db:         Async DB session.
        agent_fn:   LangChain agent callable (injected to keep this layer decoupled).

    Returns:
        LayerResult with response, metadata, and route information.
    """
    t_start = time.monotonic()
    request_id = str(uuid.uuid4())[:8]

    # ── 1. Sanitise input ─────────────────────────────────────────────────────
    clean_message = _sanitise(message)
    if not clean_message:
        return LayerResult(
            response="I didn't quite catch that. Could you please rephrase?",
            intent="general", route="sanitisation_empty",
            request_id=request_id,
            total_duration_ms=round((time.monotonic() - t_start) * 1000, 1),
        )

    # ── 2. Rate limit ─────────────────────────────────────────────────────────
    allowed = await _check_rate_limit(session_id)
    if not allowed:
        logger.warning(f"Rate limit hit for session {session_id[:8]}")
        return LayerResult(
            response=(
                "You've sent quite a few messages in a short time. "
                "Please wait a moment before trying again, or contact the front desk for immediate assistance."
            ),
            intent="general", route="rate_limited",
            request_id=request_id,
            total_duration_ms=round((time.monotonic() - t_start) * 1000, 1),
        )

    # ── 3. Full response cache check ──────────────────────────────────────────
    resp_key = _response_cache_key(session_id, clean_message)
    cached_resp = await cache_get(resp_key)
    if cached_resp:
        logger.debug(f"[{request_id}] Full response cache HIT")
        return LayerResult(
            response=cached_resp["response"],
            intent=cached_resp.get("intent", "general"),
            route=TriageRoute.CACHE_HIT,
            triage_pattern="response_cache",
            triage_confidence=1.0,
            agent_steps=cached_resp.get("agent_steps", []),
            iterations=cached_resp.get("iterations", 0),
            total_duration_ms=round((time.monotonic() - t_start) * 1000, 1),
            request_id=request_id,
            cached=True,
        )

    # ── 4. Triage ─────────────────────────────────────────────────────────────
    triage_result = triage(clean_message)
    logger.info(
        f"[{request_id}] session={session_id[:8]} "
        f"route={triage_result.route} "
        f"pattern={triage_result.matched_pattern} "
        f"confidence={triage_result.confidence:.2f} "
        f"msg={clean_message[:60]!r}"
    )

    response_text: Optional[str] = None
    intent = "general"
    agent_steps = []
    iterations = 0

    # ── 5. Fast path: Greeting ────────────────────────────────────────────────
    if triage_result.route == TriageRoute.GREETING:
        response_text = _greeting_response(clean_message, triage_result.matched_pattern)
        intent = "general"

    # ── 6. Fast path: Simple FAQ ──────────────────────────────────────────────
    elif triage_result.route == TriageRoute.SIMPLE_FAQ:
        response_text = await _handle_simple_faq(clean_message)
        intent = "faq"
        if response_text is None:
            # Vector search returned nothing — escalate to agent
            logger.info(f"[{request_id}] FAQ fast path miss, escalating to agent")
            triage_result.route = TriageRoute.AGENT

    # ── 7. Fast path: Simple availability ────────────────────────────────────
    elif triage_result.route == TriageRoute.SIMPLE_BOOK:
        response_text = await _handle_simple_booking(clean_message, db)
        intent = "booking"
        if response_text is None:
            # Date parsing failed or no results — escalate to agent
            logger.info(f"[{request_id}] Booking fast path miss, escalating to agent")
            triage_result.route = TriageRoute.AGENT

    # ── 8. Agent path ─────────────────────────────────────────────────────────
    if triage_result.route == TriageRoute.AGENT or response_text is None:
        agent_result = await agent_fn(
            message=clean_message,
            history=history,
            db=db,
            session_id=session_id,
        )
        response_text = agent_result.response
        intent        = agent_result.intent
        agent_steps   = agent_result.steps
        iterations    = agent_result.iterations
        triage_result.route = TriageRoute.AGENT

    # ── 9. Cache the response ─────────────────────────────────────────────────
    if triage_result.route != TriageRoute.CACHE_HIT:
        ttl = RESPONSE_CACHE_TTL if triage_result.route in (
            TriageRoute.GREETING, TriageRoute.SIMPLE_FAQ
        ) else 120  # shorter TTL for dynamic booking/agent results
        await cache_set(resp_key, {
            "response":    response_text,
            "intent":      intent,
            "agent_steps": [
                {"tool_name": s.tool_name, "tool_input": s.tool_input,
                 "tool_result": s.tool_result, "duration_ms": s.duration_ms}
                for s in (agent_steps if hasattr(agent_steps[0], "tool_name") else [])
            ] if agent_steps else [],
            "iterations":  iterations,
        }, ttl=ttl)

    total_ms = round((time.monotonic() - t_start) * 1000, 1)
    logger.info(
        f"[{request_id}] done — route={triage_result.route} "
        f"intent={intent} total={total_ms}ms"
    )

    return LayerResult(
        response=response_text,
        intent=intent,
        route=str(triage_result.route),
        triage_pattern=triage_result.matched_pattern,
        triage_confidence=triage_result.confidence,
        agent_steps=agent_steps,
        iterations=iterations,
        total_duration_ms=total_ms,
        request_id=request_id,
        cached=False,
    )
