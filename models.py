from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import date
from enum import Enum


# ─── Enums ────────────────────────────────────────────────────────────────────

class RoomType(str, Enum):
    standard = "standard"
    deluxe = "deluxe"
    suite = "suite"
    penthouse = "penthouse"


class BookingStatus(str, Enum):
    pending = "pending"
    confirmed = "confirmed"
    cancelled = "cancelled"
    completed = "completed"


# ─── Room Models ──────────────────────────────────────────────────────────────

class RoomBase(BaseModel):
    room_number: str
    room_type: RoomType
    floor: int
    capacity: int
    price_per_night: float
    amenities: List[str] = []
    description: Optional[str] = None


class RoomAvailabilityRequest(BaseModel):
    check_in: date
    check_out: date
    room_type: Optional[RoomType] = None
    guests: Optional[int] = 1


class RoomAvailabilityResponse(BaseModel):
    room_id: int
    room_number: str
    room_type: RoomType
    price_per_night: float
    total_price: float
    nights: int
    capacity: int
    amenities: List[str]
    description: Optional[str]


# ─── Booking Models ───────────────────────────────────────────────────────────

class BookingCreateRequest(BaseModel):
    room_id: int
    guest_name: str = Field(..., min_length=2, max_length=100)
    guest_email: str = Field(..., pattern=r"^[\w\.-]+@[\w\.-]+\.\w+$")
    guest_phone: Optional[str] = None
    check_in: date
    check_out: date
    special_requests: Optional[str] = None
    num_guests: int = Field(default=1, ge=1)


class BookingResponse(BaseModel):
    booking_id: int
    confirmation_code: str
    room_number: str
    room_type: RoomType
    guest_name: str
    guest_email: str
    check_in: date
    check_out: date
    nights: int
    total_price: float
    status: BookingStatus
    special_requests: Optional[str]


class BookingCancelRequest(BaseModel):
    booking_id: int
    guest_email: str


# ─── NLP / Text-to-SQL Models ─────────────────────────────────────────────────

class NLPQueryRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=500)
    session_id: Optional[str] = None


class NLPQueryResponse(BaseModel):
    """Public response — SQL is an internal implementation detail, never exposed."""
    query: str
    natural_response: str
    results: List[dict]
    row_count: int = 0
    cached: bool = False


class _NLPInternalResult(BaseModel):
    """Internal-only: carries the generated SQL for logging/caching without leaking it."""
    query: str
    generated_sql: str          # kept server-side only
    results: List[dict]
    natural_response: str
    row_count: int
    cached: bool = False


# ─── Vector Search Models ─────────────────────────────────────────────────────

class VectorSearchRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=300)
    top_k: int = Field(default=3, ge=1, le=10)
    category: Optional[str] = None  # "faq", "amenities", "policies"


class VectorSearchResult(BaseModel):
    content: str
    score: float
    category: Optional[str]
    source: Optional[str]


class VectorSearchResponse(BaseModel):
    query: str
    results: List[VectorSearchResult]
    cached: bool = False


# ─── Concierge Chat Models ─────────────────────────────────────────────────────

class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str


class AgentStepModel(BaseModel):
    tool_name: str
    tool_input: dict
    tool_result: dict
    duration_ms: float


class ConciergeRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    session_id: str
    history: Optional[List[ChatMessage]] = []


class ConciergeResponse(BaseModel):
    session_id: str
    response: str
    intent: Optional[str] = None
    suggested_actions: Optional[List[str]] = []
    agent_steps: Optional[List[AgentStepModel]] = []
    iterations: Optional[int] = 0
    total_duration_ms: Optional[float] = 0.0
    # FastAPI layer metadata
    route: Optional[str] = None              # which path handled the request
    triage_pattern: Optional[str] = None     # which triage rule fired
    triage_confidence: Optional[float] = None
    request_id: Optional[str] = None
    cached: Optional[bool] = False
    # Multi-agent metadata
    agent_used: Optional[str] = None   # which specialist agent handled this request
