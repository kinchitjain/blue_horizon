"""
search.py — Search and concierge router for Blue Horizon.

This router is intentionally thin. All orchestration logic lives in
services/fastapi_layer.py, which handles:
  - Input sanitisation
  - Rate limiting
  - Full response caching
  - Request triage (greeting / FAQ / booking / agent)
  - Fast-path handling (no LangChain for simple queries)
  - Escalation to LangChain AgentExecutor when needed
  - Response enrichment with route metadata

The router's only jobs are:
  1. Accept and validate the HTTP request (Pydantic)
  2. Load session history from Redis
  3. Delegate to fastapi_layer.process_request()
  4. Persist the turn to Redis session history
  5. Return the typed HTTP response
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
import logging

from database import get_db
from redis_client import session_append, session_get
from models import (
    VectorSearchRequest, VectorSearchResponse,
    ConciergeRequest, ConciergeResponse, AgentStepModel,
)
from services.vector_search import vector_search, build_index
from services.fastapi_layer import process_request
from services.lc_agent import run_agent as lc_run_agent
from config import get_settings

router = APIRouter(tags=["Search & Concierge"])
logger = logging.getLogger(__name__)
settings = get_settings()

ACTIONS_MAP = {
    "booking":        ["Check availability", "Make a reservation", "View my booking"],
    "faq":            ["View hotel policies", "Contact front desk"],
    "recommendation": ["Browse amenities", "View dining options"],
    "general":        ["Explore services", "Speak to concierge"],
}


# ─── Vector Search ────────────────────────────────────────────────────────────

@router.post("/search", response_model=VectorSearchResponse)
async def semantic_search(req: VectorSearchRequest):
    """Semantic search over hotel FAQs, amenities, and policies."""
    from redis_client import cache_get, cache_set, vector_search_key
    import services.vector_search as vs

    cache_key = vector_search_key(req.query, req.top_k, req.category)
    cached = await cache_get(cache_key)
    if cached:
        cached["cached"] = True
        return cached

    # Check index is populated before searching
    if vs._index is None or len(vs._index.docstore.docs) == 0:
        raise HTTPException(
            status_code=503,
            detail="Vector search index is empty. Call POST /search/rebuild-index to build it.",
        )

    results = await vector_search(query=req.query, top_k=req.top_k, category=req.category)

    # 0 results = no match found, not an error — return empty list gracefully
    response = VectorSearchResponse(query=req.query, results=results, cached=False)
    if results:
        await cache_set(cache_key, response.model_dump(), ttl=600)
    return response


# ─── Index Management ─────────────────────────────────────────────────────────

@router.post("/search/rebuild-index", tags=["Admin"])
async def rebuild_vector_index(db: AsyncSession = Depends(get_db)):
    """Rebuild the LlamaIndex vector index from hotel_documents."""
    from services.vector_search import build_index, _clear_persist_dir, _persist_dir
    import services.vector_search as vs

    # Step 1: fetch documents
    result = await db.execute(
        text("SELECT id, category, title, content, source FROM hotel_documents")
    )
    docs = [dict(row) for row in result.mappings().all()]
    if not docs:
        raise HTTPException(status_code=404, detail="No documents found in hotel_documents table.")

    # Step 2: force-clear old index from disk and memory
    await _clear_persist_dir()
    vs._index = None   # reset in-memory index so next search uses the fresh one

    # Step 3: rebuild
    await build_index(docs)

    # Step 4: verify it worked
    doc_count = len(vs._index.docstore.docs) if vs._index else 0

    return {
        "message": f"Vector index rebuilt with {len(docs)} documents.",
        "documents": len(docs),
        "indexed": doc_count,
        "persist_dir": str(_persist_dir()),
    }


@router.get("/search/debug", tags=["Admin"])
async def debug_vector_index():
    """Show the current state of the vector index for debugging."""
    import services.vector_search as vs
    from services.vector_search import _persist_dir

    persist_dir = _persist_dir()
    docstore_path = persist_dir / "docstore.json"

    index_info = {
        "in_memory_index": vs._index is not None,
        "in_memory_doc_count": len(vs._index.docstore.docs) if vs._index else 0,
        "persist_dir": str(persist_dir),
        "docstore_on_disk": docstore_path.exists(),
    }

    # Try a test retrieval if index exists
    if vs._index and len(vs._index.docstore.docs) > 0:
        try:
            from llama_index.core.retrievers import VectorIndexRetriever
            retriever = VectorIndexRetriever(index=vs._index, similarity_top_k=1)
            nodes = retriever.retrieve("spa")
            index_info["test_query_spa"] = f"{len(nodes)} results"
            if nodes:
                index_info["sample_result"] = nodes[0].text[:100]
        except Exception as e:
            index_info["test_query_error"] = str(e)

    return index_info


@router.post("/context/refresh", tags=["Admin"])
async def refresh_hotel_context(db: AsyncSession = Depends(get_db)):
    """
    Force-refresh the Aria hotel context snapshot from Neon.
    Call this after updating rooms, prices, or hotel_documents.
    """
    from redis_client import cache_delete
    from services.db_context import get_hotel_snapshot, SNAPSHOT_KEY
    await cache_delete(SNAPSHOT_KEY)
    snapshot = await get_hotel_snapshot(db)
    return {
        "message": "Hotel context refreshed from Neon.",
        "rooms": len(snapshot.get("rooms", [])),
        "documents": len(snapshot.get("docs", [])),
    }


# ─── Concierge ────────────────────────────────────────────────────────────────

@router.post("/concierge", response_model=ConciergeResponse)
async def concierge_chat(
    req: ConciergeRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    AI concierge endpoint with a FastAPI optimisation layer.

    Request flow:
      FastAPI router
        → fastapi_layer.process_request()
            → sanitise input
            → rate limit check (Redis)
            → full response cache check (Redis)
            → triage: greeting | simple_faq | simple_booking | agent
            → fast path OR LangChain AgentExecutor
            → cache result
        → persist session turn (Redis)
        → return ConciergeResponse with route metadata
    """
    # Load session history; allow client-provided override for stateless clients
    history = await session_get(req.session_id)
    if req.history:
        history = [{"role": m.role, "content": m.content} for m in req.history]

    # Delegate to the FastAPI orchestration layer
    result = await process_request(
        message=req.message,
        session_id=req.session_id,
        history=history,
        db=db,
        agent_fn=lc_run_agent,
    )

    # Persist this turn to Redis (skip for cache hits — already stored)
    if not result.cached:
        await session_append(req.session_id, "user", req.message)
        await session_append(req.session_id, "assistant", result.response)

    # Serialise agent steps (handle both dataclass and dict forms)
    steps = []
    for s in result.agent_steps or []:
        if hasattr(s, "tool_name"):
            steps.append(AgentStepModel(
                tool_name=s.tool_name,
                tool_input=s.tool_input,
                tool_result=s.tool_result if isinstance(s.tool_result, dict) else {"raw": str(s.tool_result)},
                duration_ms=s.duration_ms,
            ))

    return ConciergeResponse(
        session_id=req.session_id,
        response=result.response,
        intent=result.intent,
        suggested_actions=ACTIONS_MAP.get(result.intent, []),
        agent_steps=steps,
        iterations=result.iterations,
        total_duration_ms=result.total_duration_ms,
        route=result.route,
        triage_pattern=result.triage_pattern,
        triage_confidence=result.triage_confidence,
        request_id=result.request_id,
        cached=result.cached,
        agent_used=getattr(result, "agent_used", None),
    )
