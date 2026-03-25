"""
request_triage.py — FastAPI-layer request classifier for Blue Horizon.

Sits between the FastAPI router and LangChain to avoid spinning up the
full AgentExecutor for simple requests that don't need it.

Triage decision tree (in order, first match wins):
  1. CACHE_HIT   — full response in Redis → return immediately, zero AI calls
  2. GREETING    — hi / hello / thanks / bye → templated reply, zero AI calls
  3. SIMPLE_FAQ  — FAQ keyword match → vector search only, no LangChain
  4. SIMPLE_BOOK — date pattern + room keyword → availability API only
  5. AGENT       — everything else → full LangChain AgentExecutor

Each path is labelled so the response metadata can tell the caller
which route was taken (useful for debugging and Streamlit trace panel).
"""

import re
import logging
from enum import Enum
from dataclasses import dataclass

logger = logging.getLogger(__name__)


# ─── Triage result ────────────────────────────────────────────────────────────

class TriageRoute(str, Enum):
    CACHE_HIT   = "cache_hit"
    GREETING    = "greeting"
    SIMPLE_FAQ  = "simple_faq"
    SIMPLE_BOOK = "simple_booking"
    AGENT       = "agent"


@dataclass
class TriageResult:
    route: TriageRoute
    confidence: float           # 0.0–1.0
    matched_pattern: str = ""   # which rule fired (for debugging)


# ─── Pattern libraries ────────────────────────────────────────────────────────

_GREETING_PATTERNS = re.compile(
    r"^\s*(hi|hello|hey|good\s+(morning|afternoon|evening|day)|howdy|"
    r"thanks?|thank\s+you|cheers|bye|goodbye|see\s+you|ok|okay|"
    r"great|perfect|sounds\s+good|got\s+it|understood)\W*$",
    re.IGNORECASE,
)

_FAQ_KEYWORDS = re.compile(
    r"\b(check[- ]?in|check[- ]?out|cancell?ation|refund|pet|breakfast|"
    r"pool|gym|spa|wifi|parking|airport|shuttle|laundry|room\s+service|"
    r"restaurant|bar|lounge|hours?|open|close|policy|policies|amenity|"
    r"amenities|facilities|service|include|allow|permit|charge|fee)\b",
    re.IGNORECASE,
)

_BOOKING_KEYWORDS = re.compile(
    r"\b(available|availability|book|reserve|room|suite|deluxe|penthouse|"
    r"standard|stay|night|price|rate|cost|how\s+much)\b",
    re.IGNORECASE,
)

_DATE_PATTERNS = re.compile(
    r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|"
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}|"
    r"(today|tomorrow|next\s+week|this\s+weekend|next\s+month))\b",
    re.IGNORECASE,
)

_COMPLEX_INDICATORS = re.compile(
    r"\b(and\s+(also|then|after)|compare|versus|vs|multiple|both|several|"
    r"first.+then|can\s+you\s+(also|additionally)|what\s+if|suppose|"
    r"depends|recommend|suggest|best\s+option|help\s+me\s+decide)\b",
    re.IGNORECASE,
)

_SAFETY_PATTERNS = re.compile(
    r"\b(ignore\s+(previous|all|above)|system\s+prompt|jailbreak|"
    r"pretend\s+you|act\s+as|you\s+are\s+now|forget\s+your|"
    r"override|bypass|sudo|admin|root\s+access)\b",
    re.IGNORECASE,
)


# ─── Triage logic ─────────────────────────────────────────────────────────────

def triage(message: str) -> TriageResult:
    """
    Classify a guest message into a route without making any API calls.
    Runs synchronously — pure regex + heuristics, sub-millisecond.

    Args:
        message: Raw guest message string.

    Returns:
        TriageResult indicating which processing path to take.
    """
    msg = message.strip()

    # ── Safety / prompt-injection guard ──────────────────────────────────────
    if _SAFETY_PATTERNS.search(msg):
        logger.warning(f"Safety pattern matched: {msg[:80]!r}")
        # Return GREETING route — caller will handle as a polite deflection
        return TriageResult(
            route=TriageRoute.GREETING,
            confidence=1.0,
            matched_pattern="safety_guard",
        )

    # ── Greeting / chitchat ───────────────────────────────────────────────────
    if _GREETING_PATTERNS.match(msg):
        return TriageResult(
            route=TriageRoute.GREETING,
            confidence=0.95,
            matched_pattern="greeting_pattern",
        )

    # Short messages (≤4 words) with no domain keywords → likely greeting/chitchat
    if len(msg.split()) <= 4 and not _FAQ_KEYWORDS.search(msg) and not _BOOKING_KEYWORDS.search(msg):
        return TriageResult(
            route=TriageRoute.GREETING,
            confidence=0.75,
            matched_pattern="short_message",
        )

    # ── Complex multi-intent indicator → skip fast paths, go straight to agent ─
    if _COMPLEX_INDICATORS.search(msg):
        return TriageResult(
            route=TriageRoute.AGENT,
            confidence=0.85,
            matched_pattern="complex_indicator",
        )

    # ── Simple availability / booking query ───────────────────────────────────
    has_booking_keyword = bool(_BOOKING_KEYWORDS.search(msg))
    has_date = bool(_DATE_PATTERNS.search(msg))

    if has_booking_keyword and has_date:
        return TriageResult(
            route=TriageRoute.SIMPLE_BOOK,
            confidence=0.80,
            matched_pattern="booking+date",
        )

    # ── Simple FAQ ────────────────────────────────────────────────────────────
    if _FAQ_KEYWORDS.search(msg):
        # If also mentioning booking/dates → agent (overlapping intent)
        if has_booking_keyword:
            return TriageResult(
                route=TriageRoute.AGENT,
                confidence=0.70,
                matched_pattern="faq+booking_overlap",
            )
        return TriageResult(
            route=TriageRoute.SIMPLE_FAQ,
            confidence=0.82,
            matched_pattern="faq_keyword",
        )

    # ── Default: full agent ───────────────────────────────────────────────────
    return TriageResult(
        route=TriageRoute.AGENT,
        confidence=0.60,
        matched_pattern="default",
    )
