"""The full question-answering flow for one chat message.

retrieve -> (fallback with no LLM call | generate) -> log to chat_logs.

Kept separate from the HTTP route so the same function can be reused by
scripts such as `scripts/eval.py`.
"""

import time

from app import db
from app.config import get_settings
from app.rag import generator
from app.rag.prompts import FALLBACK_ANSWER
from app.rag.retriever import retrieve


def fallback_response() -> dict:
    return {"answer": FALLBACK_ANSWER, "citations": [], "answered": False}


def answer_question(bot: dict, question: str, history: list[dict]) -> dict:
    """Answer a visitor's question for `bot` and record it in the chat log."""
    started = time.perf_counter()
    settings = get_settings()

    chunks = retrieve(bot["id"], question, settings.top_k, settings.min_relevance)
    if chunks:
        response = generator.generate_answer(question, chunks, history)
    else:
        # Nothing relevant in the documents: answer with the fallback and skip the LLM entirely.
        response = fallback_response()

    latency_ms = int((time.perf_counter() - started) * 1000)
    db.log_chat(bot["id"], question, response["answered"], latency_ms)
    return response
