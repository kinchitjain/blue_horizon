"""
db_context.py — Live Neon database context for Aria's system prompt.

The problem this solves:
  Without this, Aria has ZERO knowledge of actual hotel data — she doesn't know
  room numbers, prices, amenities, policies, or availability. Every factual
  question requires a tool call to the database, adding 500ms–2s latency.

The solution:
  At the start of each request we fetch a live snapshot from Neon covering:
    - All active rooms with current prices, amenities, and today's occupancy
    - All hotel documents (FAQs, policies, amenities descriptions)
  This is formatted into a structured context block and injected into Aria's
  system prompt. Claude can then answer most factual questions DIRECTLY from
  the injected context with zero tool calls.

  Tool calls are still used for:
    - Future availability checks (specific date ranges)
    - Booking lookups (confirmation codes)
    - Complex analytics queries

Caching:
  The snapshot is cached in Redis with a 5-minute TTL per session.
  This means repeated messages in the same conversation don't re-query Neon.
  The snapshot refreshes automatically when the TTL expires.
"""

import json
import logging
from datetime import date
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from sql_loader import Q
from redis_client import cache_get, cache_set

logger = logging.getLogger(__name__)

SNAPSHOT_TTL = 300   # 5 minutes — balance freshness vs DB load
SNAPSHOT_KEY = "blue_horizon:hotel_snapshot"


async def _fetch_snapshot(db: AsyncSession) -> dict:
    """Fetch the live hotel state from Neon."""

    # Rooms with live occupancy
    room_result = await db.execute(Q("bookings/get_hotel_snapshot"))
    rooms = [dict(row) for row in room_result.mappings().all()]

    # Hotel documents (policies, FAQs, amenities)
    doc_result = await db.execute(Q("bookings/get_hotel_policies"))
    docs = [dict(row) for row in doc_result.mappings().all()]

    return {"rooms": rooms, "docs": docs, "fetched_at": str(date.today())}


async def get_hotel_snapshot(db: AsyncSession) -> dict:
    """
    Return the hotel snapshot, using Redis cache when available.
    Falls back to direct DB fetch on cache miss or error.
    """
    cached = await cache_get(SNAPSHOT_KEY)
    if cached:
        logger.debug("Hotel snapshot served from Redis cache")
        return cached

    try:
        snapshot = await _fetch_snapshot(db)
        await cache_set(SNAPSHOT_KEY, snapshot, ttl=SNAPSHOT_TTL)
        logger.info(
            f"Hotel snapshot fetched from Neon — "
            f"{len(snapshot['rooms'])} rooms, {len(snapshot['docs'])} documents"
        )
        return snapshot
    except Exception as e:
        logger.error(f"Failed to fetch hotel snapshot: {e}")
        return {"rooms": [], "docs": [], "fetched_at": str(date.today())}


def build_hotel_context(snapshot: dict) -> str:
    """
    Format the snapshot into a structured context block for Aria's system prompt.
    This is what gets injected so Aria can answer questions directly from Neon data.
    """
    rooms = snapshot.get("rooms", [])
    docs  = snapshot.get("docs", [])

    if not rooms and not docs:
        return ""

    lines = ["═══ LIVE HOTEL DATA FROM DATABASE ═══\n"]

    # ── Rooms section ──────────────────────────────────────────────────────────
    if rooms:
        lines.append("ROOMS & PRICING (live from database):")
        by_type: dict[str, list] = {}
        for r in rooms:
            rt = r["room_type"].title()
            by_type.setdefault(rt, []).append(r)

        for room_type, type_rooms in by_type.items():
            lines.append(f"\n  {room_type} Rooms:")
            for r in type_rooms:
                amenities = ", ".join(r["amenities"] or [])
                status    = "🔴 Occupied today" if r["today_status"] == "occupied" else "🟢 Available today"
                lines.append(
                    f"    • Room {r['room_number']} (Floor {r['floor']}) — "
                    f"${r['price_per_night']:.0f}/night — "
                    f"Capacity: {r['capacity']} guests — "
                    f"{status}"
                )
                if r.get("description"):
                    lines.append(f"      {r['description']}")
                if amenities:
                    lines.append(f"      Amenities: {amenities}")

    # ── Policies & documents section ──────────────────────────────────────────
    if docs:
        lines.append("\nHOTEL POLICIES & INFORMATION (from database):")
        by_cat: dict[str, list] = {}
        for d in docs:
            cat = d["category"].title()
            by_cat.setdefault(cat, []).append(d)

        for category, cat_docs in by_cat.items():
            lines.append(f"\n  {category}:")
            for d in cat_docs:
                lines.append(f"    [{d['title']}]")
                # Wrap content at ~120 chars for readability
                content = d["content"]
                lines.append(f"    {content}")

    lines.append("\n═══ END OF LIVE HOTEL DATA ═══")
    return "\n".join(lines)


def build_system_prompt(hotel_context: str) -> str:
    """
    Build Aria's full system prompt with live Neon data injected.
    The static persona is combined with the dynamic database snapshot.
    """
    base = """You are Aria, the AI concierge for Blue Horizon Luxury Hotel.
You are warm, professional, and deeply knowledgeable about the hotel.

You have access to LIVE hotel data injected below from the database — use it to answer
questions directly WITHOUT calling tools whenever possible.

Use tools only when you need:
  - check_room_availability: Real-time availability for SPECIFIC future dates
  - get_booking: Look up a specific guest reservation by confirmation code
  - query_database: Complex analytics or data not in the snapshot below
  - search_hotel_info: Detailed search across hotel knowledge base

RESPONSE GUIDELINES:
  - Answer room price/amenity questions directly from the data below — no tool call needed.
  - Answer policy/FAQ questions directly from the data below — no tool call needed.
  - For availability on specific dates, ALWAYS use check_room_availability tool.
  - Format prices as $X/night or $X total.
  - Keep responses concise (3–5 sentences) unless the guest needs full detail.
  - Never expose tool names, SQL, or technical implementation details.
  - If something is unavailable, suggest a graceful alternative."""

    if hotel_context:
        return base + "\n\n" + hotel_context
    return base
