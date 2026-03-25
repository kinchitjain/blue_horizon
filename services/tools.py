"""
tools.py — Tool schemas and implementations for the Blue Horizon agentic concierge.

The agent (Claude) decides autonomously which tools to call, in what order,
and with what arguments — replacing the old fixed pipeline of:
  classify_intent → vector_search → generate_response  (3 serial Claude calls)

With a single agentic loop that can:
  - Search hotel knowledge
  - Query the live database in natural language
  - Check room availability
  - Look up booking details
  - All chained together as needed with self-correction
"""

import re
import logging
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from services.vector_search import vector_search as _vector_search
from sql_loader import Q

logger = logging.getLogger(__name__)

# ─── Tool Schemas (sent to Claude as tools=[]) ────────────────────────────────

TOOL_SCHEMAS = [
    {
        "name": "search_hotel_info",
        "description": (
            "Search the hotel knowledge base for information about amenities, "
            "policies, FAQs, dining, spa, check-in/out times, or any hotel service. "
            "Use this whenever a guest asks about hotel facilities or policies."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Natural language search query about hotel information.",
                },
                "category": {
                    "type": "string",
                    "enum": ["faq", "amenities", "policies", "services"],
                    "description": "Optional category filter to narrow results.",
                },
                "top_k": {
                    "type": "integer",
                    "description": "Number of results to return (1-5). Default 3.",
                    "default": 3,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "check_room_availability",
        "description": (
            "Check which rooms are available for given dates. "
            "Use this when a guest asks about booking, availability, prices, or room types."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "check_in": {
                    "type": "string",
                    "description": "Check-in date in YYYY-MM-DD format.",
                },
                "check_out": {
                    "type": "string",
                    "description": "Check-out date in YYYY-MM-DD format.",
                },
                "room_type": {
                    "type": "string",
                    "enum": ["standard", "deluxe", "suite", "penthouse"],
                    "description": "Optional room type filter.",
                },
                "guests": {
                    "type": "integer",
                    "description": "Number of guests (default 1).",
                    "default": 1,
                },
            },
            "required": ["check_in", "check_out"],
        },
    },
    {
        "name": "query_database",
        "description": (
            "Run a natural language query against the hotel database. "
            "Use this for specific data questions: occupancy stats, pricing summaries, "
            "booking counts, or any structured data not covered by other tools."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "Natural language question to convert to SQL and execute.",
                },
            },
            "required": ["question"],
        },
    },
    {
        "name": "get_booking",
        "description": (
            "Retrieve details of a specific booking by confirmation code or booking ID. "
            "Use this when a guest asks about their existing reservation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "confirmation_code": {
                    "type": "string",
                    "description": "Booking confirmation code (e.g. BH-XXXXXXX).",
                },
                "guest_email": {
                    "type": "string",
                    "description": "Guest email for identity verification.",
                },
            },
            "required": ["confirmation_code", "guest_email"],
        },
    },
]


# ─── Tool Implementations ─────────────────────────────────────────────────────

async def run_search_hotel_info(inputs: dict) -> dict:
    """Execute semantic search over hotel_documents."""
    try:
        results = await _vector_search(
            query=inputs["query"],
            top_k=inputs.get("top_k", 3),
            category=inputs.get("category"),
        )
        if not results:
            return {"status": "no_results", "message": "No relevant hotel information found."}
        return {
            "status": "ok",
            "results": [
                {
                    "category": r.category,
                    "content": r.content,
                    "relevance": r.score,
                    "source": r.source,
                }
                for r in results
            ],
        }
    except Exception as e:
        logger.error(f"search_hotel_info error: {e}")
        return {"status": "error", "message": str(e)}


async def run_check_room_availability(inputs: dict, db: AsyncSession) -> dict:
    """Query the database for available rooms."""
    try:
        check_in = date.fromisoformat(inputs["check_in"])
        check_out = date.fromisoformat(inputs["check_out"])
        guests = inputs.get("guests", 1)
        room_type = inputs.get("room_type")
        nights = (check_out - check_in).days

        if nights <= 0:
            return {"status": "error", "message": "check_out must be after check_in."}

        result = await db.execute(
            Q("tools/get_available_rooms"),
            {"check_in": check_in, "check_out": check_out,
             "room_type": room_type, "guests": guests, "nights": nights},
        )
        rows = result.mappings().all()
        if not rows:
            return {"status": "ok", "available": False, "rooms": [], "nights": nights}

        return {
            "status": "ok",
            "available": True,
            "nights": nights,
            "check_in": str(check_in),
            "check_out": str(check_out),
            "rooms": [
                {
                    "room_id": row["id"],
                    "room_number": row["room_number"],
                    "room_type": row["room_type"],
                    "price_per_night": float(row["price_per_night"]),
                    "total_price": float(row["total_price"]),
                    "capacity": row["capacity"],
                    "amenities": row["amenities"] or [],
                    "description": row["description"],
                }
                for row in rows
            ],
        }
    except Exception as e:
        logger.error(f"check_room_availability error: {e}")
        return {"status": "error", "message": str(e)}


# Forbidden SQL pattern guard
_FORBIDDEN_SQL = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)


async def run_query_database(inputs: dict, db: AsyncSession, sql_generator) -> dict:
    """
    Convert natural language → SQL → execute → return results.
    Includes a self-correction loop: if execution fails, the error is returned
    to the agent so it can retry with a corrected query.
    """
    question = inputs["question"]
    last_error = None

    for attempt in range(1, 4):  # up to 3 self-correction attempts
        try:
            sql = await sql_generator(
                question if attempt == 1
                else f"{question}\n\nPrevious attempt failed with error: {last_error}\nPlease fix the SQL."
            )
            if not sql:
                return {"status": "error", "message": "Could not generate a safe SQL query for this question."}

            if _FORBIDDEN_SQL.search(sql):
                return {"status": "error", "message": "Only SELECT queries are permitted."}

            result = await db.execute(text(sql))
            rows = [dict(r) for r in result.mappings().all()]

            logger.info(f"query_database attempt {attempt} succeeded: {sql[:80]}")
            return {
                "status": "ok",
                "sql": sql,
                "rows": rows[:50],
                "row_count": len(rows),
            }

        except Exception as e:
            last_error = str(e)
            logger.warning(f"query_database attempt {attempt} failed: {e}")

    return {
        "status": "error",
        "message": f"Query failed after 3 attempts. Last error: {last_error}",
    }


async def run_get_booking(inputs: dict, db: AsyncSession) -> dict:
    """Retrieve a booking by confirmation code + email."""
    try:
        result = await db.execute(
            Q("tools/get_booking_by_code"),
            {"code": inputs["confirmation_code"].upper(), "email": inputs["guest_email"].lower()},
        )
        row = result.mappings().first()
        if not row:
            return {"status": "not_found", "message": "No booking found with those details."}

        return {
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
        }
    except Exception as e:
        logger.error(f"get_booking error: {e}")
        return {"status": "error", "message": str(e)}


# ─── Dispatcher ───────────────────────────────────────────────────────────────

async def dispatch_tool(
    tool_name: str,
    tool_input: dict,
    db: AsyncSession,
    sql_generator,
) -> Any:
    """Route a tool call to its implementation and return the result."""
    if tool_name == "search_hotel_info":
        return await run_search_hotel_info(tool_input)
    elif tool_name == "check_room_availability":
        return await run_check_room_availability(tool_input, db)
    elif tool_name == "query_database":
        return await run_query_database(tool_input, db, sql_generator)
    elif tool_name == "get_booking":
        return await run_get_booking(tool_input, db)
    else:
        return {"status": "error", "message": f"Unknown tool: {tool_name}"}
