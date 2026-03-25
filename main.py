import sys
import os

# ── Must be set before any LangChain import ──────────────────────────────────
# Forces LangChain to use Pydantic V2 mode for BasePromptTemplate and all
# other model classes — eliminates the "upgrade to V2" deprecation error.
os.environ["LANGCHAIN_PYDANTIC_V2"] = "1"

# Ensure the project root is on sys.path so that routers and services
# can import sibling modules (database, models, config, redis_client, etc.)
sys.path.insert(0, os.path.dirname(__file__))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import logging

from config import get_settings
from database import init_db
from redis_client import get_redis, close_redis
from routers import bookings, nlp, search

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)
settings = get_settings()


# ─── Lifespan (startup / shutdown) ───────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🏨 Blue Horizon backend starting up...")

    # Initialise PostgreSQL schema + seed data
    await init_db()

    # Warm up Redis connection (non-fatal if unavailable)
    try:
        await get_redis()
    except Exception as e:
        logger.warning(f"Redis unavailable at startup: {e} — continuing without cache.")

    logger.info("✅ All services ready.")
    yield

    # Graceful shutdown
    await close_redis()
    logger.info("Blue Horizon backend shut down.")


# ─── App ──────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Blue Horizon AI Concierge API",
    description=(
        "Luxury hotel concierge backend powering room bookings, "
        "NLP queries, vector search, and AI-driven guest interactions."
    ),
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# ─── CORS ─────────────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # Tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─── Routers ──────────────────────────────────────────────────────────────────

app.include_router(bookings.router)
app.include_router(nlp.router)
app.include_router(search.router)


# ─── Health & Root ────────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
async def root():
    return {
        "service": settings.app_name,
        "version": settings.app_version,
        "status": "operational",
        "docs": "/docs",
    }


@app.get("/health", tags=["Health"])
async def health_check():
    import asyncio
    from database import engine

    checks   = {}
    critical = {}   # only these cause 503

    # ── PostgreSQL (critical) ─────────────────────────────────────────────────
    try:
        async with engine.connect() as conn:
            from sqlalchemy import text
            await asyncio.wait_for(conn.execute(text("SELECT 1")), timeout=5.0)
        checks["postgres"]   = {"status": "ok"}
        critical["postgres"] = True
    except asyncio.TimeoutError:
        checks["postgres"]   = {"status": "error", "detail": "query timeout"}
        critical["postgres"] = False
    except Exception as e:
        checks["postgres"]   = {"status": "error", "detail": str(e)[:100]}
        critical["postgres"] = False

    # ── Redis (non-critical — app works without it) ───────────────────────────
    try:
        from redis_client import redis_health
        redis_info = await asyncio.wait_for(redis_health(), timeout=3.0)
        checks["redis"] = redis_info
    except asyncio.TimeoutError:
        checks["redis"] = {"status": "timeout", "detail": "Redis did not respond in 3s"}
    except Exception as e:
        checks["redis"] = {"status": "error", "detail": str(e)[:100]}

    # ── SQL loader (critical) ─────────────────────────────────────────────────
    try:
        from sql_loader import list_queries
        q_count = len(list_queries())
        checks["sql_queries"]   = {"status": "ok", "count": q_count}
        critical["sql_queries"] = q_count > 0
    except Exception as e:
        checks["sql_queries"]   = {"status": "error", "detail": str(e)[:100]}
        critical["sql_queries"] = False

    # ── Determine overall status ──────────────────────────────────────────────
    # 503 only if a CRITICAL service (postgres, sql_loader) is down
    # Redis failure = "degraded" but still 200 — app functions without cache
    all_critical_ok = all(critical.values())
    redis_ok        = checks.get("redis", {}).get("status") == "ok"

    if all_critical_ok and redis_ok:
        overall_status = "healthy"
        http_status    = 200
    elif all_critical_ok:
        overall_status = "degraded"   # Redis down but app works
        http_status    = 200          # ← 200 so load balancers don't pull it
    else:
        overall_status = "unhealthy"
        http_status    = 503

    return JSONResponse(
        status_code=http_status,
        content={
            "status":  overall_status,
            "checks":  checks,
            "note":    "Redis is non-critical — app operates without caching." if not redis_ok else None,
        },
    )
