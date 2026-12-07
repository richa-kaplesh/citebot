"""End-to-end tests for /api/chat and /health (fake embedder, mocked Groq)."""

import pytest

from app import db
from app.rag.ingest import ingest_document
from app.rag.prompts import FALLBACK_ANSWER


@pytest.fixture
def ready_bot(bot, handbook_pdf):
    document = db.create_document(bot["id"], "hr-policy.pdf")
    ingest_document(bot["id"], document["id"], handbook_pdf, "hr-policy.pdf")
    return bot


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_answer_cites_correct_file_and_page(client, ready_bot, fake_llm):
    response = client.post(
        "/api/chat",
        json={"public_key": ready_bot["public_key"], "message": "How many days of paid leave do employees get?"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["answered"] is True
    assert body["answer"] == "Employees get 18 days of paid leave per year [1]."
    assert body["citations"][0]["filename"] == "hr-policy.pdf"
    assert body["citations"][0]["page"] == 2  # [1] is the best match: the leave page
    assert "18 days of paid leave" in body["citations"][0]["snippet"]
    assert len(fake_llm.calls) == 1


def test_off_topic_question_returns_fallback_without_llm_call(client, ready_bot, fake_llm):
    response = client.post(
        "/api/chat",
        json={"public_key": ready_bot["public_key"], "message": "Quantum chromodynamics gluon spin?"},
    )
    assert response.json() == {"answer": FALLBACK_ANSWER, "citations": [], "answered": False}
    assert fake_llm.calls == []


def test_bot_without_documents_returns_fallback(client, bot, fake_llm):
    response = client.post("/api/chat", json={"public_key": bot["public_key"], "message": "Leave?"})
    assert response.json()["answered"] is False
    assert fake_llm.calls == []


def test_unknown_public_key_is_404(client):
    response = client.post("/api/chat", json={"public_key": "pk_nope", "message": "Hello"})
    assert response.status_code == 404


def test_message_over_1000_chars_is_rejected(client, bot):
    response = client.post("/api/chat", json={"public_key": bot["public_key"], "message": "x" * 1001})
    assert response.status_code == 422


def test_history_is_trimmed_to_last_8_turns(client, ready_bot, fake_llm):
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i}"} for i in range(20)]
    client.post(
        "/api/chat",
        json={"public_key": ready_bot["public_key"], "message": "paid leave days?", "history": history},
    )
    sent_history = [m["content"] for m in fake_llm.calls[0][1:-1]]
    assert sent_history == ["turn 16", "turn 17", "turn 18", "turn 19"]  # LLM sees last 4 of the 8 kept


def test_chats_are_logged(client, ready_bot, fake_llm):
    client.post("/api/chat", json={"public_key": ready_bot["public_key"], "message": "paid leave days?"})
    client.post("/api/chat", json={"public_key": ready_bot["public_key"], "message": "zebra xylophone"})
    with db.connect() as conn:
        rows = conn.execute("SELECT question, answered FROM chat_logs ORDER BY id").fetchall()
    assert [(r["question"], r["answered"]) for r in rows] == [("paid leave days?", 1), ("zebra xylophone", 0)]


def test_groq_rate_limit_gives_friendly_503(client, ready_bot, monkeypatch):
    import httpx
    import groq
    from app.rag import generator

    def overloaded(messages):
        response = httpx.Response(429, request=httpx.Request("POST", "https://api.groq.com"))
        raise groq.RateLimitError("rate limited", response=response, body=None)

    monkeypatch.setattr(generator, "call_llm", overloaded)
    response = client.post("/api/chat", json={"public_key": ready_bot["public_key"], "message": "paid leave days?"})
    assert response.status_code == 503
    assert "busy" in response.json()["detail"]
