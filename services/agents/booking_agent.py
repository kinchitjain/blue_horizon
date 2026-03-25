"""
agents/booking_agent.py — Specialist agent for all booking operations.

Responsibilities:
  - Check room availability for specific date ranges
  - Retrieve existing reservations by confirmation code
  - Answer pricing and room-type questions from live Neon data
  - Handle cancellation enquiries

This agent is invoked by the Orchestrator when it detects booking intent.
It has direct access to the Neon database via SQLAlchemy tools.
"""

import json
import logging
from datetime import date
from typing import Optional

from langchain_anthropic import ChatAnthropic
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import StructuredTool
from langchain.agents import AgentExecutor, create_tool_calling_agent
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from sql_loader import Q
from config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# ─── Input Schemas ────────────────────────────────────────────────────────────

class AvailabilityInput(BaseModel):
    check_in:  str           = Field(..., description="Check-in date YYYY-MM-DD.")
    check_out: str           = Field(..., description="Check-out date YYYY-MM-DD.")
    room_type: Optional[str] = Field(None, description="standard|deluxe|suite|penthouse")
    guests:    int           = Field(1, ge=1, description="Number of guests.")

class BookingLookupInput(BaseModel):
    confirmation_code: str = Field(..., description="Booking code e.g. BH-XXXXXXX.")
    guest_email:       str = Field(..., description="Guest email for verification.")

# ─── Prompt ───────────────────────────────────────────────────────────────────

BOOKING_SYSTEM = """You are the Booking Specialist for Blue Horizon Luxury Hotel.
You handle room availability, pricing, and reservation enquiries with precision.

Guidelines:
- Always use check_availability when a guest asks about specific dates.
- Always use lookup_booking when a guest references a confirmation code.
- Present room options clearly: type, room number, price per night, total, amenities.
- If no rooms are available, apologise and suggest alternative dates or room types.
- Never fabricate prices or availability — only use tool results.
- Keep responses concise and actionable."""

# ─── Agent Factory ────────────────────────────────────────────────────────────

def build_booking_agent(db: AsyncSession, hotel_context: str = "") -> AgentExecutor:
    """Build and return a booking specialist AgentExecutor."""

    llm = ChatAnthropic(
        model="claude-sonnet-4-20250514",
        api_key=settings.anthropic_api_key,
        max_tokens=800,
        temperature=0.1,
    )

    # ── Tool: availability ───────────────────────────────────────────────────
    async def _check_availability(
        check_in: str, check_out: str,
        room_type: Optional[str] = None, guests: int = 1
    ) -> str:
        try:
            ci = date.fromisoformat(check_in)
            co = date.fromisoformat(check_out)
            nights = (co - ci).days
            if nights <= 0:
                return json.dumps({"error": "check_out must be after check_in."})
            result = await db.execute(
                Q("tools/get_available_rooms"),
                {"check_in": ci, "check_out": co,
                 "room_type": room_type, "guests": guests, "nights": nights},
            )
            rows = result.mappings().all()
            if not rows:
                return json.dumps({"available": False, "nights": nights,
                                   "message": "No rooms available for these dates."})
            return json.dumps({
                "available": True, "nights": nights,
                "check_in": check_in, "check_out": check_out,
                "rooms": [
                    {
                        "room_number": r["room_number"], "room_type": r["room_type"],
                        "price_per_night": float(r["price_per_night"]),
                        "total_price": float(r["total_price"]),
                        "capacity": r["capacity"],
                        "amenities": list(r["amenities"] or []),
                        "description": r["description"],
                    }
                    for r in rows
                ],
            })
        except Exception as e:
            logger.error(f"BookingAgent availability error: {e}")
            return json.dumps({"error": str(e)})

    # ── Tool: booking lookup ─────────────────────────────────────────────────
    async def _lookup_booking(confirmation_code: str, guest_email: str) -> str:
        try:
            result = await db.execute(
                Q("tools/get_booking_by_code"),
                {"code": confirmation_code.upper(), "email": guest_email.lower()},
            )
            row = result.mappings().first()
            if not row:
                return json.dumps({"found": False,
                                   "message": "No booking found with those details."})
            return json.dumps({
                "found": True,
                "confirmation_code": row["confirmation_code"],
                "room_number": row["room_number"],
                "room_type": row["room_type"],
                "guest_name": row["guest_name"],
                "check_in": str(row["check_in"]),
                "check_out": str(row["check_out"]),
                "total_price": float(row["total_price"]),
                "status": row["status"],
                "special_requests": row["special_requests"],
            })
        except Exception as e:
            logger.error(f"BookingAgent lookup error: {e}")
            return json.dumps({"error": str(e)})

    tools = [
        StructuredTool.from_function(
            coroutine=_check_availability,
            name="check_availability",
            description="Check real-time room availability and pricing for specific dates.",
            args_schema=AvailabilityInput,
        ),
        StructuredTool.from_function(
            coroutine=_lookup_booking,
            name="lookup_booking",
            description="Retrieve an existing reservation by confirmation code and email.",
            args_schema=BookingLookupInput,
        ),
    ]

    system = BOOKING_SYSTEM
    if hotel_context:
        system += f"\n\nCurrent hotel room data:\n{hotel_context}"

    prompt = ChatPromptTemplate.from_messages([
        ("system", system),
        MessagesPlaceholder(variable_name="chat_history"),
        ("human", "{input}"),
        MessagesPlaceholder(variable_name="agent_scratchpad"),
    ])

    agent = create_tool_calling_agent(llm=llm, tools=tools, prompt=prompt)
    return AgentExecutor(
        agent=agent, tools=tools,
        max_iterations=4, handle_parsing_errors=True, verbose=False,
    )
