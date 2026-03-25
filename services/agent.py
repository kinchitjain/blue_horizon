"""
agent.py — ReAct agentic loop for Blue Horizon.

Replaces the old fixed pipeline:
  OLD: classify_intent() → vector_search() → messages.create()   (3 API calls, rigid)
  NEW: Single agentic loop where Claude autonomously:
       1. Receives the guest message + conversation history
       2. Decides which tools to call (search, availability, DB query, booking lookup)
       3. Receives tool results and decides whether to call more tools or respond
       4. Generates a final grounded response
       5. Self-corrects if a tool fails (especially SQL errors)

The loop runs for up to MAX_ITERATIONS tool-use turns before forcing a final response.
Every tool call and result is recorded in agent_steps for full observability.
"""

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

import anthropic
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from services.tools import TOOL_SCHEMAS, dispatch_tool
from services.text_to_sql import generate_sql

logger = logging.getLogger(__name__)
settings = get_settings()

claude = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

MAX_ITERATIONS = 6  # Hard cap on tool-use turns per request

AGENT_SYSTEM = """You are Aria, the AI concierge for Blue Horizon Luxury Hotel.
You are warm, professional, and deeply knowledgeable about the hotel.

You have access to tools that let you look up real hotel information:
- search_hotel_info: Search FAQs, amenities, policies, and services
- check_room_availability: Check real-time room availability and pricing
- query_database: Query the hotel database for statistics or specific data
- get_booking: Look up a guest's existing reservation

IMPORTANT GUIDELINES:
- Always use tools to fetch real data before answering factual questions.
- Never guess prices, availability, or policies — use the tools.
- If check_room_availability returns rooms, list them clearly with prices and amenities.
- For booking questions, use get_booking to verify details before responding.
- Keep final responses concise (3–5 sentences) unless the guest needs detailed information.
- If a tool returns an error, acknowledge it gracefully and suggest alternatives.
- Never expose tool names, SQL, or technical details to the guest.
- Today's date is available via your knowledge — use it for relative date references."""


# ─── Agent Step (for observability) ──────────────────────────────────────────

@dataclass
class AgentStep:
    tool_name: str
    tool_input: dict
    tool_result: dict
    duration_ms: float


@dataclass
class AgentResult:
    response: str
    intent: str
    steps: list[AgentStep] = field(default_factory=list)
    iterations: int = 0
    total_duration_ms: float = 0.0


# ─── Intent inference (from final response, no extra API call) ────────────────

def _infer_intent(steps: list[AgentStep], message: str) -> str:
    """
    Infer intent from which tools were actually called — zero extra API calls.
    Falls back to keyword matching on the message.
    """
    tool_names = {s.tool_name for s in steps}
    if "check_room_availability" in tool_names:
        return "booking"
    if "get_booking" in tool_names:
        return "booking"
    if "search_hotel_info" in tool_names:
        msg_lower = message.lower()
        if any(w in msg_lower for w in ["recommend", "suggest", "best", "favourite"]):
            return "recommendation"
        return "faq"
    if "query_database" in tool_names:
        return "general"
    return "general"


# ─── Core Agentic Loop ────────────────────────────────────────────────────────

async def run_agent(
    message: str,
    history: list[dict],
    db: AsyncSession,
    session_id: str,
) -> AgentResult:
    """
    Execute the ReAct agentic loop.

    Args:
        message:    Current guest message.
        history:    Conversation history [{role, content}, ...].
        db:         Async database session for tool execution.
        session_id: Guest session ID (for logging).

    Returns:
        AgentResult with the final response, intent, all tool steps, and timings.
    """
    t_start = time.monotonic()
    steps: list[AgentStep] = []

    # Build the messages array: history + current user turn
    messages = list(history) + [{"role": "user", "content": message}]

    iteration = 0

    while iteration < MAX_ITERATIONS:
        iteration += 1

        # ── Call Claude with tools ─────────────────────────────────────────────
        response = await claude.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1024,
            system=AGENT_SYSTEM,
            tools=TOOL_SCHEMAS,
            messages=messages,
        )

        # ── Check stop reason ─────────────────────────────────────────────────
        if response.stop_reason == "end_turn":
            # Claude is done — extract the text response
            text_blocks = [b.text for b in response.content if b.type == "text"]
            final_response = " ".join(text_blocks).strip()
            break

        if response.stop_reason != "tool_use":
            # Unexpected stop reason — use whatever text we have
            text_blocks = [b.text for b in response.content if b.type == "text"]
            final_response = " ".join(text_blocks).strip() or "I apologise, I encountered an unexpected issue."
            break

        # ── Process tool calls ────────────────────────────────────────────────
        # Append Claude's full response (including tool_use blocks) to messages
        messages.append({"role": "assistant", "content": response.content})

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue

            tool_name = block.name
            tool_input = block.input
            tool_use_id = block.id

            logger.info(
                f"[session={session_id[:8]}] iteration={iteration} "
                f"tool={tool_name} input={json.dumps(tool_input)[:120]}"
            )

            t_tool = time.monotonic()
            result = await dispatch_tool(tool_name, tool_input, db, generate_sql)
            duration_ms = (time.monotonic() - t_tool) * 1000

            steps.append(AgentStep(
                tool_name=tool_name,
                tool_input=tool_input,
                tool_result=result,
                duration_ms=round(duration_ms, 1),
            ))

            logger.info(
                f"[session={session_id[:8]}] tool={tool_name} "
                f"status={result.get('status','?')} duration={duration_ms:.0f}ms"
            )

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "content": json.dumps(result, default=str),
            })

        # Feed all tool results back to Claude in a single user turn
        messages.append({"role": "user", "content": tool_results})

    else:
        # MAX_ITERATIONS reached — force a graceful fallback response
        logger.warning(f"[session={session_id[:8]}] Agent hit MAX_ITERATIONS={MAX_ITERATIONS}")
        fallback = await claude.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=300,
            system=AGENT_SYSTEM,
            messages=messages + [{
                "role": "user",
                "content": "Please provide a concise final response to the guest based on what you've found so far.",
            }],
        )
        text_blocks = [b.text for b in fallback.content if b.type == "text"]
        final_response = " ".join(text_blocks).strip()

    total_ms = (time.monotonic() - t_start) * 1000
    intent = _infer_intent(steps, message)

    logger.info(
        f"[session={session_id[:8]}] Agent complete — "
        f"iterations={iteration} tools_called={len(steps)} "
        f"total={total_ms:.0f}ms intent={intent}"
    )

    return AgentResult(
        response=final_response,
        intent=intent,
        steps=steps,
        iterations=iteration,
        total_duration_ms=round(total_ms, 1),
    )
