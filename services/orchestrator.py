"""
orchestrator.py — Multi-agent orchestrator for Blue Horizon.

Architecture:
  Guest message
       ↓
  Orchestrator (Aria) — classifies intent, delegates to specialist
       ├── BookingAgent    → availability, reservations, lookups
       ├── KnowledgeAgent  → FAQs, policies, amenities
       ├── AnalyticsAgent  → NL→SQL database queries
       └── ConciergeAgent  → recommendations, personalisation

Why multi-agent over single-agent:
  - Each specialist has a focused system prompt → better, more consistent answers
  - Smaller context per agent → faster responses, lower token cost
  - Independent temperature settings: Analytics=0.0 (precise), Concierge=0.4 (warm)
  - Easy to add new specialists (e.g. MaintenanceAgent, EventsAgent) without
    touching existing agents
  - Failure isolation: one agent crashing doesn't affect others

Routing strategy:
  1. FastAPI triage layer handles greetings and cached responses (no agent call)
  2. Orchestrator classifies intent from the message
  3. Appropriate specialist agent is invoked with focused context
  4. Response is returned with routing metadata for observability
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from services.agents.booking_agent   import build_booking_agent
from services.agents.knowledge_agent import build_knowledge_agent
from services.agents.analytics_agent import build_analytics_agent
from services.agents.concierge_agent import build_concierge_agent
from services.db_context             import get_hotel_snapshot, build_hotel_context
from services.lc_memory              import get_windowed_history, seed_history

logger = logging.getLogger(__name__)


# ─── Intent classifier (keyword-based, zero API call) ────────────────────────

def _classify_intent(message: str) -> str:
    """
    Classify guest message into one of four specialist domains.
    Pure keyword matching — no API call, sub-millisecond.
    """
    msg = message.lower()

    booking_keywords = [
        "available", "availability", "book", "reserve", "reservation",
        "check-in", "check-out", "check in", "check out", "room", "suite",
        "penthouse", "deluxe", "standard", "price", "rate", "cost",
        "night", "stay", "dates", "cancel", "cancellation", "confirmation",
        "bh-", "my booking",
    ]
    knowledge_keywords = [
        "spa", "gym", "pool", "restaurant", "dining", "breakfast", "lunch",
        "dinner", "bar", "lounge", "wifi", "parking", "pet", "policy",
        "hour", "open", "close", "facility", "amenity", "service",
        "include", "allow", "permit",
    ]
    analytics_keywords = [
        "how many", "total", "count", "average", "statistics", "stat",
        "occupancy", "revenue", "report", "data", "number of", "how much",
        "summary", "breakdown",
    ]

    booking_score   = sum(1 for k in booking_keywords   if k in msg)
    knowledge_score = sum(1 for k in knowledge_keywords if k in msg)
    analytics_score = sum(1 for k in analytics_keywords if k in msg)

    scores = {
        "booking":   booking_score,
        "knowledge": knowledge_score,
        "analytics": analytics_score,
    }

    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return "concierge"  # default to warm general assistant

    return best


# ─── Result model ─────────────────────────────────────────────────────────────

@dataclass
class OrchestratorResult:
    response:         str
    intent:           str
    agent_used:       str
    total_duration_ms: float
    steps:            list = field(default_factory=list)
    iterations:       int  = 0


# ─── Orchestrator ─────────────────────────────────────────────────────────────

async def run_orchestrator(
    message:    str,
    history:    list[dict],
    db:         AsyncSession,
    session_id: str,
) -> OrchestratorResult:
    """
    Route a guest message to the appropriate specialist agent.

    Flow:
      1. Fetch live hotel snapshot from Neon (cached 5 min)
      2. Build hotel context string for agent prompts
      3. Classify intent (keyword-based, 0 API calls)
      4. Seed / load conversation history from Redis
      5. Invoke the specialist agent
      6. Return unified OrchestratorResult
    """
    t_start = time.monotonic()

    # ── 1. Fetch live hotel context from Neon ─────────────────────────────────
    snapshot     = await get_hotel_snapshot(db)
    hotel_ctx    = build_hotel_context(snapshot)
    room_count   = len(snapshot.get("rooms", []))
    doc_count    = len(snapshot.get("docs",  []))

    # ── 2. Classify intent ────────────────────────────────────────────────────
    intent = _classify_intent(message)
    logger.info(
        f"[session={session_id[:8]}] Orchestrator → intent={intent} "
        f"context={room_count}rooms/{doc_count}docs"
    )

    # ── 3. Seed / load conversation history ───────────────────────────────────
    if history:
        await seed_history(session_id, history)
    chat_history = await get_windowed_history(session_id)

    # ── 4. Build input dict for agent ─────────────────────────────────────────
    agent_input = {"input": message, "chat_history": chat_history}

    # ── 5. Invoke specialist agent ────────────────────────────────────────────
    response  = ""
    agent_key = intent

    try:
        if intent == "booking":
            executor = build_booking_agent(db, hotel_ctx)
            result   = await executor.ainvoke(agent_input)

        elif intent == "knowledge":
            executor = build_knowledge_agent(hotel_ctx)
            result   = await executor.ainvoke(agent_input)

        elif intent == "analytics":
            executor = build_analytics_agent(db)
            result   = await executor.ainvoke(agent_input)

        else:  # concierge / general
            agent_key = "concierge"
            executor  = build_concierge_agent(hotel_ctx)
            result    = await executor.ainvoke(agent_input)

        # Extract response text (handle string or list of content blocks)
        raw = result.get("output", "")
        if isinstance(raw, list):
            response = " ".join(
                b.get("text", "") if isinstance(b, dict) else str(b)
                for b in raw
            ).strip()
        else:
            response = str(raw).strip()

        if not response:
            response = "I apologise, I was unable to process your request. Please try again."

    except Exception as e:
        logger.error(f"[session={session_id[:8]}] {agent_key} agent error: {e}")
        # Graceful fallback — answer from hotel context without tool calls
        response = (
            "I encountered an issue retrieving that information. "
            "Our front desk team is available 24/7 and would be happy to assist you directly."
        )

    total_ms = round((time.monotonic() - t_start) * 1000, 1)
    logger.info(
        f"[session={session_id[:8]}] Orchestrator done — "
        f"agent={agent_key} total={total_ms}ms"
    )

    return OrchestratorResult(
        response=response,
        intent=intent,
        agent_used=agent_key,
        total_duration_ms=total_ms,
    )
