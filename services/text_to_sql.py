import anthropic
import logging
import re
from typing import Tuple
from config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

# ─── Database Schema Context ──────────────────────────────────────────────────

DB_SCHEMA = """
Tables in the Blue Horizon hotel database:

rooms (
    id              SERIAL PRIMARY KEY,
    room_number     VARCHAR(10),
    room_type       VARCHAR(20),   -- 'standard', 'deluxe', 'suite', 'penthouse'
    floor           INTEGER,
    capacity        INTEGER,
    price_per_night NUMERIC(10,2),
    amenities       TEXT[],
    description     TEXT,
    is_active       BOOLEAN
)

bookings (
    id                  SERIAL PRIMARY KEY,
    confirmation_code   VARCHAR(12),
    room_id             INTEGER REFERENCES rooms(id),
    guest_name          VARCHAR(100),
    guest_email         VARCHAR(150),
    guest_phone         VARCHAR(20),
    check_in            DATE,
    check_out           DATE,
    num_guests          INTEGER,
    total_price         NUMERIC(10,2),
    status              VARCHAR(20),   -- 'pending', 'confirmed', 'cancelled', 'completed'
    special_requests    TEXT
)

hotel_documents (
    id          SERIAL PRIMARY KEY,
    category    VARCHAR(50),   -- 'faq', 'amenities', 'policies', 'services'
    title       VARCHAR(200),
    content     TEXT,
    source      VARCHAR(100)
)
"""

SYSTEM_PROMPT = f"""You are a PostgreSQL SQL expert for Blue Horizon, a luxury hotel management system.

Your job is to convert natural language questions into valid, safe PostgreSQL SELECT queries.

Database schema:
{DB_SCHEMA}

Rules:
1. Output ONLY a valid SQL SELECT query — no explanation, no markdown, no backticks.
2. Never produce INSERT, UPDATE, DELETE, DROP, or any mutating SQL.
3. Always use parameterised-safe constructs (no raw user string interpolation).
4. Limit results to 50 rows maximum unless the user specifically asks for more.
5. For date comparisons, use ISO format (YYYY-MM-DD).
6. For room availability, a room is available if it does NOT appear in bookings
   with status != 'cancelled' and overlapping dates.
7. Use descriptive column aliases so results are human-readable.
8. If the question cannot be answered with SQL, respond with exactly: CANNOT_ANSWER
"""

RESPONSE_SYSTEM = """You are a warm and professional AI concierge for Blue Horizon Luxury Hotel.

Given a guest's question and the SQL query results, produce a natural, friendly 2-4 sentence response.
- Be concise but helpful.
- Format prices as USD (e.g. $349/night).
- Mention room types and key amenities where relevant.
- If results are empty, apologise gracefully and suggest alternatives.
- Never mention SQL or database terminology.
"""


# ─── Text-to-SQL Pipeline ─────────────────────────────────────────────────────

async def generate_sql(natural_query: str) -> str:
    """Convert a natural language query to a PostgreSQL SELECT statement."""
    message = await client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=500,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": natural_query}],
    )
    sql = message.content[0].text.strip()

    # Safety guard: reject if SQL contains mutating keywords
    forbidden = re.compile(
        r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE)\b",
        re.IGNORECASE,
    )
    if forbidden.search(sql) or sql == "CANNOT_ANSWER":
        logger.warning(f"Unsafe or unanswerable SQL generated for query: {natural_query!r}")
        return None

    logger.info(f"Generated SQL: {sql}")
    return sql


async def generate_natural_response(query: str, sql: str, results: list) -> str:
    """Turn SQL results back into a friendly guest-facing answer."""
    results_text = str(results[:10]) if results else "No results found."
    prompt = (
        f"Guest question: {query}\n\n"
        f"SQL query used: {sql}\n\n"
        f"Query results: {results_text}\n\n"
        "Please provide a natural, friendly response to the guest."
    )
    message = await client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=300,
        system=RESPONSE_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[0].text.strip()


async def classify_intent(message: str) -> str:
    """Classify guest message intent for routing: booking | faq | recommendation | general."""
    prompt = (
        f"Classify this hotel guest message into exactly one category: "
        f"booking, faq, recommendation, or general.\n\n"
        f"Message: {message}\n\n"
        f"Reply with only the category word."
    )
    msg = await client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=10,
        messages=[{"role": "user", "content": prompt}],
    )
    intent = msg.content[0].text.strip().lower()
    return intent if intent in ("booking", "faq", "recommendation", "general") else "general"
