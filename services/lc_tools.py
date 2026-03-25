"""
lc_tools.py — LangChain tool definitions for Blue Horizon.

Replaces the manual TOOL_SCHEMAS dict + dispatch_tool() pattern in tools.py.

LangChain's @tool / StructuredTool gives us:
  - Automatic JSON schema generation from Pydantic models (no hand-written dicts)
  - Native async support via acoroutine
  - Automatic docstring → description for the LLM
  - Type-safe inputs validated before execution

Because our tools need a live database session (which changes per request),
we use a factory function `build_tools(db, sql_generator)` that returns a list
of fully-bound LangChain tools with the session captured in async closures.
"""

import json
import logging
import re
from datetime import date
from typing import Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.vector_search import vector_search as _vector_search
from sql_loader import Q

logger = logging.getLogger(__name__)

# ─── Input Schemas (Pydantic → LangChain auto-generates JSON schema) ──────────

class SearchHotelInfoInput(BaseModel):
    query: str = Field(..., description="Natural language query about hotel facilities, policies, or services.")
    category: Optional[str] = Field(None, description="Optional filter: faq | amenities | policies | services")
    top_k: int = Field(3, description="Number of results to return (1–5).", ge=1, le=5)


class CheckRoomAvailabilityInput(BaseModel):
    check_in: str = Field(..., description="Check-in date in YYYY-MM-DD format.")
    check_out: str = Field(..., description="Check-out date in YYYY-MM-DD format.")
    room_type: Optional[str] = Field(None, description="Optional filter: standard | deluxe | suite | penthouse")
    guests: int = Field(1, description="Number of guests.", ge=1)


class QueryDatabaseInput(BaseModel):
    question: str = Field(..., description="Natural language question to convert to SQL and execute.")


class GetBookingInput(BaseModel):
    confirmation_code: str = Field(..., description="Booking confirmation code, e.g. BH-XXXXXXX.")
    guest_email: str = Field(..., description="Guest email address for identity verification.")


# ─── SQL safety guard ─────────────────────────────────────────────────────────

_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)


# ─── Tool factory ─────────────────────────────────────────────────────────────

def build_tools(db: AsyncSession, sql_generator) -> list:
    """
    Build and return a list of LangChain StructuredTools bound to the
    current request's database session.

    Args:
        db:            SQLAlchemy async session for the current request.
        sql_generator: Async callable (str) -> str that converts NL to SQL.

    Returns:
        List of LangChain tools ready to pass to the agent.
    """

    # ── Tool 1: Hotel knowledge search ──────────────────────────────────────

    async def _search_hotel_info(query: str, category: Optional[str] = None, top_k: int = 3) -> str:
        """Search the hotel knowledge base for FAQs, amenities, policies, and services."""
        try:
            results = await _vector_search(query=query, top_k=top_k, category=category)
            if not results:
                return json.dumps({"status": "no_results", "message": "No relevant hotel information found."})
            return json.dumps({
                "status": "ok",
                "results": [
                    {
                        "category": r.category,
                        "content": r.content,
                        "relevance": round(r.score, 3),
                        "source": r.source,
                    }
                    for r in results
                ],
            })
        except Exception as e:
            logger.error(f"search_hotel_info error: {e}")
            return json.dumps({"status": "error", "message": str(e)})

    search_tool = StructuredTool.from_function(
        coroutine=_search_hotel_info,
        name="search_hotel_info",
        description=(
            "Search the hotel knowledge base for information about amenities, policies, FAQs, "
            "dining, spa, check-in/out times, or any hotel service. "
            "Use this whenever a guest asks about hotel facilities or policies."
        ),
        args_schema=SearchHotelInfoInput,
        return_direct=False,
    )

    # ── Tool 2: Room availability ────────────────────────────────────────────

    async def _check_room_availability(
        check_in: str, check_out: str,
        room_type: Optional[str] = None, guests: int = 1,
    ) -> str:
        """Check real-time room availability and pricing for given dates."""
        try:
            ci = date.fromisoformat(check_in)
            co = date.fromisoformat(check_out)
            nights = (co - ci).days
            if nights <= 0:
                return json.dumps({"status": "error", "message": "check_out must be after check_in."})

            result = await db.execute(
                Q("tools/get_available_rooms"),
                {"check_in": ci, "check_out": co, "room_type": room_type,
                 "guests": guests, "nights": nights},
            )
            rows = result.mappings().all()
            if not rows:
                return json.dumps({"status": "ok", "available": False, "nights": nights, "rooms": []})

            return json.dumps({
                "status": "ok",
                "available": True,
                "nights": nights,
                "check_in": check_in,
                "check_out": check_out,
                "rooms": [
                    {
                        "room_id": row["id"],
                        "room_number": row["room_number"],
                        "room_type": row["room_type"],
                        "price_per_night": float(row["price_per_night"]),
                        "total_price": float(row["total_price"]),
                        "capacity": row["capacity"],
                        "amenities": list(row["amenities"] or []),
                        "description": row["description"],
                    }
                    for row in rows
                ],
            })
        except Exception as e:
            logger.error(f"check_room_availability error: {e}")
            return json.dumps({"status": "error", "message": str(e)})

    availability_tool = StructuredTool.from_function(
        coroutine=_check_room_availability,
        name="check_room_availability",
        description=(
            "Check which rooms are available for given dates and return real-time pricing. "
            "Use this when a guest asks about booking, availability, prices, or room types."
        ),
        args_schema=CheckRoomAvailabilityInput,
        return_direct=False,
    )

    # ── Tool 3: NL → SQL database query with self-correction ────────────────

    async def _query_database(question: str) -> str:
        """Run a natural language query against the hotel database with automatic SQL generation."""
        last_error = None
        for attempt in range(1, 4):
            try:
                prompt = (
                    question if attempt == 1
                    else f"{question}\n\nPrevious SQL failed: {last_error}\nPlease correct the SQL."
                )
                sql = await sql_generator(prompt)
                if not sql:
                    return json.dumps({"status": "error", "message": "Could not generate a safe SQL query."})
                if _FORBIDDEN.search(sql):
                    return json.dumps({"status": "error", "message": "Only SELECT queries are permitted."})

                result = await db.execute(text(sql))
                rows = [dict(r) for r in result.mappings().all()]
                logger.info(f"query_database attempt {attempt} ok — {sql[:80]}")
                return json.dumps({"status": "ok", "sql": sql, "rows": rows[:50], "row_count": len(rows)}, default=str)

            except Exception as e:
                last_error = str(e)
                logger.warning(f"query_database attempt {attempt} failed: {e}")

        return json.dumps({"status": "error", "message": f"Failed after 3 attempts. Last error: {last_error}"})

    db_tool = StructuredTool.from_function(
        coroutine=_query_database,
        name="query_database",
        description=(
            "Run a natural language question against the hotel database. "
            "Use this for specific data: occupancy stats, pricing summaries, booking counts, "
            "or any structured data not covered by other tools."
        ),
        args_schema=QueryDatabaseInput,
        return_direct=False,
    )

    # ── Tool 4: Booking lookup ───────────────────────────────────────────────

    async def _get_booking(confirmation_code: str, guest_email: str) -> str:
        """Retrieve a booking by confirmation code and guest email."""
        try:
            result = await db.execute(
                Q("tools/get_booking_by_code"),
                {"code": confirmation_code.upper(), "email": guest_email.lower()},
            )
            row = result.mappings().first()
            if not row:
                return json.dumps({"status": "not_found", "message": "No booking found with those details."})
            return json.dumps({
                "status": "ok",
                "booking": {
                    "booking_id": row["id"],
                    "confirmation_code": row["confirmation_code"],
                    "room_number": row["room_number"],
                    "room_type": row["room_type"],
                    "guest_name": row["guest_name"],
                    "check_in": str(row["check_in"]),
                    "check_out": str(row["check_out"]),
                    "total_price": float(row["total_price"]),
                    "status": row["status"],
                    "special_requests": row["special_requests"],
                },
            })
        except Exception as e:
            logger.error(f"get_booking error: {e}")
            return json.dumps({"status": "error", "message": str(e)})

    booking_tool = StructuredTool.from_function(
        coroutine=_get_booking,
        name="get_booking",
        description=(
            "Retrieve details of a specific booking by confirmation code and guest email. "
            "Use this when a guest asks about their existing reservation."
        ),
        args_schema=GetBookingInput,
        return_direct=False,
    )

    return [search_tool, availability_tool, db_tool, booking_tool]
