from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import text
from typing import AsyncGenerator
from config import get_settings
from sql_loader import Q, sql_raw, list_queries
import logging

logger = logging.getLogger(__name__)

settings = get_settings()

# ─── Engine ───────────────────────────────────────────────────────────────────

import ssl as _ssl
import re as _re
import asyncpg
from sqlalchemy import event

_ssl_ctx = _ssl.create_default_context()
_ssl_ctx.check_hostname = False
_ssl_ctx.verify_mode = _ssl.CERT_NONE

# Strip ?sslmode=... from the URL — asyncpg uses connect_args, not URL params
_db_url = _re.sub(r"[?&]sslmode=[^&]*", "", settings.database_url).rstrip("?&")

engine = create_async_engine(
    _db_url,
    echo=settings.debug,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    connect_args={"ssl": _ssl_ctx},
)

# Strip kwargs that asyncpg doesn't support (injected by SQLAlchemy 2.x)
@event.listens_for(engine.sync_engine, "do_connect")
def strip_unsupported_kwargs(dialect, conn_rec, cargs, cparams):
    cparams.pop("channel_binding", None)
    cparams.pop("sslmode", None)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


# ─── Dependency ───────────────────────────────────────────────────────────────

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()



# ─── Schema helpers ────────────────────────────────────────────────────────────
# All SQL lives in sql/ — loaded at startup by sql_loader.py.
# database.py contains zero inline SQL.

async def _run_statements(conn, sql_block: str):
    """
    asyncpg does not allow multiple statements in a single execute() call.
    Split on semicolons and run each statement individually.
    """
    for stmt in sql_block.split(";"):
        stmt = stmt.strip()
        if stmt:
            await conn.execute(text(stmt))


async def init_db():
    """Drop, recreate, and seed all tables using sql/ files."""
    async with engine.begin() as conn:
        await _run_statements(conn, sql_raw("schema/drop"))
        await _run_statements(conn, sql_raw("schema/create"))
        await _run_statements(conn, sql_raw("schema/seed"))
    logger.info(f"Database initialised — {len(list_queries())} SQL queries loaded.")

    # Auto-rebuild the vector index from the freshly seeded hotel_documents
    try:
        from services.vector_search import build_index
        async with AsyncSessionLocal() as session:
            from sqlalchemy import text as _text
            result = await session.execute(
                _text("SELECT id, category, title, content, source FROM hotel_documents")
            )
            docs = [dict(row) for row in result.mappings().all()]
        if docs:
            await build_index(docs)
            logger.info(f"Vector index built with {len(docs)} documents.")
        else:
            logger.warning("No hotel_documents found — vector index not built.")
    except Exception as e:
        logger.warning(f"Vector index build failed (non-fatal): {e}")
