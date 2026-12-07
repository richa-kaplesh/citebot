"""Text embeddings with fastembed (runs locally on CPU, no torch needed).

The model is loaded once, on first use, and shared by every request. Groq has no
embeddings API, which is why embeddings are computed locally.

Other modules should call `embedder.embed_passages(...)` / `embedder.embed_query(...)`
through the module (not `from ... import`), so tests can swap in a fake.
"""

from functools import lru_cache

from fastembed import TextEmbedding

from app.config import get_settings


@lru_cache(maxsize=1)
def _model() -> TextEmbedding:
    """Load the embedding model once (downloads it on the very first run)."""
    settings = get_settings()
    cache_dir = settings.data_path / "models"  # keep the model under data/, not the OS temp folder
    return TextEmbedding(model_name=settings.embed_model, cache_dir=str(cache_dir))


def embed_passages(texts: list[str]) -> list[list[float]]:
    """Embed document chunks in a batch."""
    return [vector.tolist() for vector in _model().passage_embed(texts)]


def embed_query(text: str) -> list[float]:
    """Embed a visitor's question."""
    return next(iter(_model().query_embed(text))).tolist()
