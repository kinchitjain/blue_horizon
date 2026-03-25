"""
sql_loader.py — Loads and caches all .sql files at application startup.

All SQL in Blue Horizon lives in the sql/ directory, organised by domain:
  sql/schema/   — DDL: drop, create, seed
  sql/bookings/ — DML for the bookings router
  sql/tools/    — DML for the agentic tools

Usage:
    from sql_loader import Q

    # In a router or service:
    result = await db.execute(Q("bookings/get_available_rooms"), params)

Q() returns a SQLAlchemy text() object, ready to pass directly to db.execute().
All files are read once at import time and held in memory — zero file I/O per request.
"""

import logging
from pathlib import Path
from sqlalchemy import text, TextClause

logger = logging.getLogger(__name__)

# ─── Resolve sql/ directory relative to this file ────────────────────────────

_SQL_DIR = Path(__file__).parent / "sql"


# ─── Load all .sql files at import time ──────────────────────────────────────

def _load_all() -> dict[str, str]:
    """
    Walk sql/ and load every .sql file into a dict keyed by
    'subdirectory/filename_without_extension'.

    e.g.  sql/bookings/get_available_rooms.sql  →  'bookings/get_available_rooms'
          sql/schema/create.sql                 →  'schema/create'
    """
    queries: dict[str, str] = {}
    if not _SQL_DIR.exists():
        logger.warning(f"sql/ directory not found at {_SQL_DIR}. Q() calls will fail.")
        return queries

    for sql_file in sorted(_SQL_DIR.rglob("*.sql")):
        key = sql_file.relative_to(_SQL_DIR).with_suffix("").as_posix()
        queries[key] = sql_file.read_text(encoding="utf-8").strip()
        logger.debug(f"Loaded SQL: {key}")

    logger.info(f"SQL loader: {len(queries)} queries loaded from {_SQL_DIR}")
    return queries


_QUERIES: dict[str, str] = _load_all()


# ─── Public API ───────────────────────────────────────────────────────────────

def Q(name: str) -> TextClause:
    """
    Return a SQLAlchemy text() object for the named query.

    Args:
        name: Path relative to sql/, without extension.
              e.g. 'bookings/get_available_rooms'
                   'schema/create'
                   'tools/get_booking_by_code'

    Raises:
        KeyError: If the query file does not exist.

    Returns:
        SQLAlchemy TextClause ready for db.execute().
    """
    if name not in _QUERIES:
        available = ", ".join(sorted(_QUERIES.keys()))
        raise KeyError(
            f"SQL query '{name}' not found. "
            f"Available queries: {available}"
        )
    return text(_QUERIES[name])


def sql_raw(name: str) -> str:
    """Return the raw SQL string (useful for logging or debugging)."""
    return _QUERIES[name]


def list_queries() -> list[str]:
    """Return all loaded query names (useful for health checks or admin endpoints)."""
    return sorted(_QUERIES.keys())


def reload() -> int:
    """Re-read all .sql files from disk (useful in development without restart)."""
    global _QUERIES
    _QUERIES = _load_all()
    return len(_QUERIES)
