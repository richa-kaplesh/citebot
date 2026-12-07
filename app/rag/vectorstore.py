"""ChromaDB access: one persistent collection per bot, named `bot_{bot_id}`.

Collections use cosine distance, so `1 - distance` is a similarity score. We
always pass our own embeddings (from `embedder.py`), so Chroma's built-in
embedding model is never loaded. Telemetry is turned off to keep everything local.
"""

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.config import get_settings

_clients: dict[str, chromadb.ClientAPI] = {}


def get_client() -> chromadb.ClientAPI:
    """Return a Chroma client for the configured data directory (one per path)."""
    path = str(get_settings().chroma_path)
    if path not in _clients:
        _clients[path] = chromadb.PersistentClient(
            path=path, settings=ChromaSettings(anonymized_telemetry=False)
        )
    return _clients[path]


def collection_name(bot_id: str) -> str:
    return f"bot_{bot_id}"


def get_collection(bot_id: str):
    """Get (or create) the bot's collection."""
    return get_client().get_or_create_collection(
        name=collection_name(bot_id),
        metadata={"hnsw:space": "cosine"},
        embedding_function=None,
    )


def delete_document_vectors(bot_id: str, document_id: str) -> None:
    """Remove every chunk that belongs to one document."""
    get_collection(bot_id).delete(where={"document_id": document_id})
