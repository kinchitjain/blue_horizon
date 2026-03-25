"""
nlp.py — NLP query router for Blue Horizon.

All SQL is generated, validated, executed, and summarised here in the middle layer.
The public API contract (NLPQueryResponse) never exposes SQL to the frontend.

Pipeline (entirely server-side):
  1. Check Redis cache
  2. Generate SQL via Claude (services/text_to_sql.py)
  3. Validate SQL — reject mutations, log the statement server-side
  4. Execute against Neon PostgreSQL with self-correction on failure (up to 3 attempts)
  5. Generate a natural language summary via Claude
  6. Cache the clean result (without SQL) in Redis
  7. Return NLPQueryResponse — natural_response + results only
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
import logging

from database import get_db
from redis_client import cache_get, cache_set, nlp_query_key
from models import NLPQueryRequest, NLPQueryResponse, _NLPInternalResult
from services.text_to_sql import generate_sql, generate_natural_response

router = APIRouter(prefix="/nlp", tags=["NLP Query"])
logger = logging.getLogger(__name__)

MAX_NLP_ROWS = 50
MAX_RETRIES = 3


async def _execute_with_retry(
    db: AsyncSession,
    natural_query: str,
) -> tuple[str, list[dict]]:
    """
    Generate SQL and execute it, retrying up to MAX_RETRIES times.
    On each failure the error is fed back to generate_sql so Claude
    can self-correct. Returns (sql, rows).
    SQL is an internal detail — the caller never sees it in the response.
    """
    last_error: str | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        corrected_prompt = (
            natural_query if attempt == 1
            else f"{natural_query}\n\nPrevious SQL attempt failed: {last_error}\nPlease fix the SQL."
        )

        sql = await generate_sql(corrected_prompt)
        if not sql:
            raise HTTPException(
                status_code=422,
                detail="Could not generate a safe SQL query for this request. "
                       "Please try rephrasing your question.",
            )

        logger.info(f"[nlp] attempt={attempt} sql={sql[:200]}")

        try:
            result = await db.execute(text(sql))
            rows = [dict(row) for row in result.mappings().all()[:MAX_NLP_ROWS]]
            return sql, rows
        except Exception as e:
            last_error = str(e)
            logger.warning(f"[nlp] attempt={attempt} sql_error={last_error}")

    raise HTTPException(
        status_code=500,
        detail="The query could not be executed after multiple attempts. "
               "Please try rephrasing your question.",
    )


@router.post("/query", response_model=NLPQueryResponse)
async def nlp_query(
    req: NLPQueryRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Convert a natural language question into a database query, execute it,
    and return a friendly natural language response alongside structured results.

    SQL is generated and executed entirely in the backend — it is never
    included in the API response.

    Example queries:
    - "Show me all available suites"
    - "How many confirmed bookings do we have?"
    - "What's the average nightly rate per room type?"
    """
    cache_key = nlp_query_key(req.query)

    cached = await cache_get(cache_key)
    if cached:
        cached["cached"] = True
        return NLPQueryResponse(**cached)

    sql, rows = await _execute_with_retry(db, req.query)

    natural_response = await generate_natural_response(req.query, sql, rows)

    internal = _NLPInternalResult(
        query=req.query,
        generated_sql=sql,
        results=rows,
        natural_response=natural_response,
        row_count=len(rows),
        cached=False,
    )

    logger.info(
        f"[nlp] query={req.query!r:.80} "
        f"sql={internal.generated_sql[:120]!r} "
        f"rows={internal.row_count}"
    )

    public = NLPQueryResponse(
        query=internal.query,
        natural_response=internal.natural_response,
        results=internal.results,
        row_count=internal.row_count,
        cached=False,
    )

    await cache_set(cache_key, public.model_dump(), ttl=120)

    return public
