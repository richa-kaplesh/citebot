"""Retrieval: question -> the most relevant chunks of the bot's documents.

Chunks whose similarity is below `MIN_RELEVANCE` are dropped. If nothing is
left, the caller skips the LLM entirely and returns the fallback answer; that is
what stops the bot from answering questions its documents don't cover.
"""

from dataclasses import dataclass

from app.rag import embedder
from app.rag.vectorstore import get_collection


@dataclass
class RetrievedChunk:
    text: str
    filename: str
    page: int
    document_id: str
    score: float  # 0..1 similarity, higher is more relevant


def retrieve(bot_id: str, query: str, top_k: int, min_relevance: float) -> list[RetrievedChunk]:
    """Return up to `top_k` chunks scoring at least `min_relevance`, best first."""
    collection = get_collection(bot_id)
    total = collection.count()
    if total == 0:
        return []

    result = collection.query(
        query_embeddings=[embedder.embed_query(query)],
        n_results=min(top_k, total),
        include=["documents", "metadatas", "distances"],
    )

    chunks = []
    for text, metadata, distance in zip(
        result["documents"][0], result["metadatas"][0], result["distances"][0]
    ):
        score = distance_to_similarity(distance)
        if score >= min_relevance:
            chunks.append(
                RetrievedChunk(
                    text=text,
                    filename=metadata["filename"],
                    page=int(metadata["page"]),
                    document_id=metadata["document_id"],
                    score=score,
                )
            )
    return chunks


def distance_to_similarity(cosine_distance: float) -> float:
    """Convert Chroma's cosine distance (0 = identical) to a 0..1 similarity."""
    return max(0.0, min(1.0, 1.0 - cosine_distance))
