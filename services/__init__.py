# Lazy imports — each module is loaded on first use, not at package import time.
# This prevents a single broken LangChain import from crashing the entire app.

__all__ = [
    "text_to_sql", "vector_search",
    "agent", "tools",
    "lc_tools", "lc_memory", "lc_agent",
    "request_triage", "fastapi_layer",
    "db_context", "orchestrator",
    "agents",
]


def __getattr__(name):
    if name in __all__:
        import importlib
        module = importlib.import_module(f".{name}", package=__name__)
        globals()[name] = module
        return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
