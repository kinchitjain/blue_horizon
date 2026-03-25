# Epic: Build Blue Horizon — AI-Powered Luxury Hotel Concierge Platform

**Project:** Blue Horizon Hotel Concierge Platform
**Goal:** Design and build a full-stack, AI-driven hotel management and guest concierge system from the ground up, enabling luxury hotel operators to offer intelligent, real-time guest interactions powered by multi-agent AI.

---

## Background

Luxury hotels rely on personalized service as a key differentiator. Today that service is bottlenecked by front-desk staff availability and manual processes. Blue Horizon replaces that bottleneck with an always-on AI concierge — capable of handling room bookings, answering policy questions, surfacing analytics, and delivering personalized guest experiences — backed by a production-grade FastAPI backend.

---

## Stories

### 1. Project Foundation & Infrastructure Setup
**Priority: High**
Establish the core project skeleton, environment config, and local development setup before any feature work begins.

- Initialize FastAPI app with lifespan management and health check endpoint
- Configure Pydantic settings for DB URL, Redis, and API keys via `.env`
- Set up async PostgreSQL connection (SQLAlchemy 2.0 + asyncpg + Neon)
- Set up Redis connection with circuit breaker for resilience
- Add Dockerfile and `docker-compose.yml` for local Postgres + Redis
- Add `.env.example` with placeholder values

---

### 2. Database Schema & Seed Data
**Priority: High**
Define the hotel's core data model and populate it with realistic seed data for development and testing.

- Design and implement `rooms` table (room type, capacity, price, amenities)
- Design and implement `bookings` table (guest info, check-in/out, status, confirmation code)
- Design and implement `hotel_documents` table (FAQs, policies, amenities — for vector search)
- Write `schema/create.sql`, `schema/drop.sql`, and `schema/seed.sql`
- Auto-run schema init on app startup via lifespan hook

---

### 3. Room Booking API
**Priority: High**
Build the REST endpoints guests and staff use to check availability and manage reservations.

- `GET /bookings/availability` — query available rooms by date range, type, and capacity
- `POST /bookings/create` — create a reservation with conflict detection and confirmation code
- `POST /bookings/cancel` — cancel an existing booking by confirmation code
- Centralize all SQL in `sql/bookings/` and load via `sql_loader.py`
- Return structured Pydantic response models for all endpoints

---

### 4. Multi-Agent AI Concierge
**Priority: High**
Build the core AI layer — four specialist agents orchestrated by intent classification — to handle the full range of guest queries.

- **Booking Agent** — availability, pricing, and reservation queries (temperature: 0.1)
- **Knowledge Agent** — FAQs, policies, amenities via vector search (temperature: 0.4)
- **Analytics Agent** — natural language to SQL for occupancy and revenue stats (temperature: 0.0)
- **Concierge Agent** — general recommendations and personalization (temperature: 0.4)
- Build keyword-based intent classifier in `orchestrator.py` (zero API calls, sub-millisecond routing)
- Expose `/concierge` POST endpoint wired through request triage → orchestrator → specialist agent

---

### 5. Request Triage Layer
**Priority: High**
Implement a FastAPI-layer optimization that short-circuits full AI for simple, cacheable, or formulaic requests.

- Detect and respond to greetings without invoking an agent
- Check Redis cache before routing to any agent
- Match simple FAQ patterns and return cached answers
- Route booking intent directly to booking logic without agent overhead
- Fall through to full multi-agent pipeline only when needed

---

### 6. Natural Language to SQL (NLP Query API)
**Priority: Medium**
Allow hotel staff to query the database in plain English, with Claude generating safe, read-only SQL.

- Build `text_to_sql.py` service: user query → Claude → validated SQL → DB result → natural language answer
- Block all mutating SQL (INSERT, UPDATE, DELETE, DROP) via regex and AST validation
- Cache NLP query results in Redis (2-min TTL, keyed by query hash)
- Expose via `POST /nlp/query` endpoint

---

### 7. Vector Search & RAG for Hotel Knowledge
**Priority: Medium**
Enable semantic search over hotel documents (FAQs, policies, services) with grounded natural language answers.

- Index `hotel_documents` content using LlamaIndex + FastEmbed (BAAI/bge-small-en-v1.5, local, no API key)
- Persist vector store to disk at `vector_store/`
- Connect LlamaIndex query engine to LLM synthesis for grounded answers (not raw chunk retrieval)
- Cache synthesized answers in Redis (10-min TTL)
- Expose via `POST /search/vector` endpoint

---

### 8. Session-Based Chat History
**Priority: Medium**
Maintain per-guest conversation context across multiple turns for coherent multi-turn interactions.

- Store and retrieve chat history from Redis keyed by session ID (1-hour TTL)
- Integrate LangChain conversation memory into agent calls
- Add in-memory LRU fallback when Redis circuit breaker is open
- Surface `session_expires_at` in concierge API responses

---

### 9. Guest-Facing Streamlit Dashboard
**Priority: Medium**
Build a luxe-styled UI for guests to interact with the concierge and view hotel information.

- Chat interface backed by the `/concierge` API
- Room availability browser
- Booking status lookup
- Navy + gold theme with Cormorant Garamond + Jost fonts

---

### 10. Observability & Structured Logging
**Priority: Medium**
Instrument the system so operators can monitor requests, agent behavior, and performance.

- Assign a UUID request ID to every incoming request; propagate through orchestrator → agent → tool
- Structured JSON logging with fields: `request_id`, `agent`, `latency_ms`, `tool`, `model_tokens`
- Capture and log Claude `usage.input_tokens` + `usage.output_tokens` per request
- Expose `/admin/usage` endpoint with per-agent token totals

---

### 11. Structured Error Handling
**Priority: Medium**
Ensure all failure modes return consistent, diagnosable error responses.

- Define custom exception classes: `BookingConflictError`, `SQLGenerationError`, `VectorSearchError`, `AgentRoutingError`
- Add global FastAPI exception handler middleware
- Return consistent `{"error_code": ..., "message": ..., "request_id": ...}` envelope

---

### 12. Input Validation & Rate Limiting
**Priority: Medium**
Guard all public endpoints against abuse and malformed input.

- Per-session rate limiting (30 req/min) via middleware; return 429 with retry-after header
- Max-length enforcement and sanitization on all free-text inputs
- SQL AST validation in addition to regex for the NLP query endpoint

---

## Out of Scope (This Epic)

- Guest authentication / auth layer
- Payment processing integration
- Multi-property / multi-hotel support
- Mobile app

---

## Definition of Done

- All High and Medium priority stories are implemented
- `/concierge`, `/bookings`, `/nlp/query`, and `/search/vector` endpoints are live and tested
- App starts cleanly from `docker-compose up` with no manual setup
- Structured logs emitted for every request with request ID tracing
- No live credentials committed to the repository
