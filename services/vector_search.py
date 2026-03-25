import logging
from typing import List, Optional
from pathlib import Path

from llama_index.core import (
    VectorStoreIndex,
    Document,
    StorageContext,
    load_index_from_storage,
    Settings as LlamaSettings,
)
from llama_index.embeddings.fastembed import FastEmbedEmbedding
from llama_index.core.retrievers import VectorIndexRetriever

from config import get_settings
from models import VectorSearchResult

logger = logging.getLogger(__name__)
settings = get_settings()

# ─── LlamaIndex Global Config ─────────────────────────────────────────────────

# Embeddings — FastEmbed runs locally, no API key required.
# BAAI/bge-small-en-v1.5 is ~25MB, downloads once on first use.
LlamaSettings.embed_model = FastEmbedEmbedding(
    model_name="BAAI/bge-small-en-v1.5",
)

# LLM — Claude Sonnet for RAG synthesis (optional — retrieval works without it)
try:
    from llama_index.llms.anthropic import Anthropic as LlamaAnthropic
    LlamaSettings.llm = LlamaAnthropic(
        model="claude-sonnet-4-20250514",
        api_key=settings.anthropic_api_key,
        max_tokens=512,
        temperature=0.2,
    )
    logger.info("LlamaIndex configured — LLM: Claude Sonnet, Embeddings: FastEmbed (local)")
except Exception as e:
    LlamaSettings.llm = None
    logger.warning(
        f"llama-index-llms-anthropic unavailable ({e}). "
        "Running in retrieval-only mode — fix with: "
        "pip install 'anthropic>=0.50.0' 'llama-index-llms-anthropic>=0.3.0' --upgrade"
    )

# ─── Index Lifecycle ──────────────────────────────────────────────────────────

_index: Optional[VectorStoreIndex] = None


def _persist_dir() -> Path:
    path = Path(settings.vector_index_persist_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


async def _clear_persist_dir():
    """Delete the persisted index directory so a stale index isn't loaded."""
    import shutil
    persist_dir = _persist_dir()
    if persist_dir.exists():
        shutil.rmtree(persist_dir)
        persist_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Cleared stale vector_store directory.")


async def build_index(documents: List[dict]) -> VectorStoreIndex:
    """
    Build (or rebuild) the vector index from hotel_documents records.
    Always clears the old persisted index first to avoid stale data.
    """
    global _index

    # Clear stale on-disk index before rebuilding
    await _clear_persist_dir()

    llama_docs = [
        Document(
            text=doc["content"],
            metadata={
                "title": doc.get("title", ""),
                "category": doc.get("category", ""),
                "source": doc.get("source", ""),
                "doc_id": str(doc.get("id", "")),
            },
        )
        for doc in documents
    ]

    _index = VectorStoreIndex.from_documents(llama_docs)
    _index.storage_context.persist(persist_dir=str(_persist_dir()))
    logger.info(f"Vector index built with {len(llama_docs)} documents.")
    return _index


async def load_or_build_index(documents: Optional[List[dict]] = None) -> VectorStoreIndex:
    """
    Return the in-memory index if already built.
    Load from disk only if the persisted index has actual documents.
    Never return a stale empty index.
    """
    global _index

    # Already loaded in memory and has documents — return it
    if _index is not None:
        doc_count = len(_index.docstore.docs)
        if doc_count > 0:
            return _index
        else:
            logger.warning("In-memory index is empty — will attempt rebuild.")
            _index = None

    persist_dir = _persist_dir()
    docstore_path = persist_dir / "docstore.json"

    if docstore_path.exists():
        try:
            storage_context = StorageContext.from_defaults(persist_dir=str(persist_dir))
            loaded = load_index_from_storage(storage_context)
            doc_count = len(loaded.docstore.docs)
            if doc_count > 0:
                _index = loaded
                logger.info(f"Vector index loaded from disk — {doc_count} documents.")
                return _index
            else:
                logger.warning("Persisted index has 0 documents — discarding and rebuilding.")
                await _clear_persist_dir()
        except Exception as e:
            logger.warning(f"Failed to load persisted index ({e}) — will rebuild.")
            await _clear_persist_dir()

    if documents:
        await build_index(documents)
        return _index

    # No documents provided and no valid index on disk — return empty
    _index = VectorStoreIndex.from_documents([])
    logger.warning("Created empty vector index — call POST /search/rebuild-index to populate.")

    return _index


# ─── Search ───────────────────────────────────────────────────────────────────

async def vector_search(
    query: str,
    top_k: int = 3,
    category: Optional[str] = None,
) -> List[VectorSearchResult]:
    """
    Perform semantic similarity search over hotel documents.
    Returns an empty list on any error (bad API key, network, empty index)
    so callers can degrade gracefully rather than crashing.
    """
    try:
        index = await load_or_build_index()

        retriever = VectorIndexRetriever(
            index=index,
            similarity_top_k=top_k * 2 if category else top_k,
        )

        nodes = retriever.retrieve(query)

        results: List[VectorSearchResult] = []
        for node in nodes:
            meta = node.metadata or {}
            node_category = meta.get("category", "")

            if category and node_category != category:
                continue

            results.append(
                VectorSearchResult(
                    content=node.text,
                    score=round(float(node.score or 0.0), 4),
                    category=node_category or None,
                    source=meta.get("source") or meta.get("title") or None,
                )
            )

            if len(results) >= top_k:
                break

        logger.info(f"Vector search '{query[:50]}' → {len(results)} results")
        return results

    except Exception as e:
        logger.error(f"Vector search failed for '{query[:50]}': {e}")
        return []


async def add_document_to_index(doc: dict):
    """Incrementally insert a single document into the live index."""
    index = await load_or_build_index()
    llama_doc = Document(
        text=doc["content"],
        metadata={
            "title": doc.get("title", ""),
            "category": doc.get("category", ""),
            "source": doc.get("source", ""),
        },
    )
    index.insert(llama_doc)
    index.storage_context.persist(persist_dir=str(_persist_dir()))
    logger.info(f"Document '{doc.get('title')}' added to vector index.")
