"""Shared pytest fixtures.

Every test gets a fresh temporary DATA_DIR, a fake embedder (fast, offline,
deterministic) and a mocked Groq call, so the suite never touches the network.
"""

import hashlib
import math
import re

import pymupdf
import pytest

from fastapi.testclient import TestClient

from app import db
from app.bots import create_bot_with_keys
from app.config import get_settings
from app.main import app
from app.rag import embedder, generator, vectorstore
from app.ratelimit import chat_limiter

FAKE_DIMENSIONS = 256
WORD = re.compile(r"[a-z0-9]+")


def fake_embedding(text: str) -> list[float]:
    """Bag-of-words hashed into a fixed-size unit vector. Texts sharing words are similar."""
    vector = [0.0] * FAKE_DIMENSIONS
    for word in WORD.findall(text.lower()):
        bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % FAKE_DIMENSIONS
        vector[bucket] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class FakeLLM:
    """Stands in for Groq: returns a canned reply and records every call."""

    def __init__(self) -> None:
        self.reply = "Employees get 18 days of paid leave per year [1]."
        self.calls: list[list[dict]] = []

    def __call__(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        return self.reply


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MIN_RELEVANCE", "0.35")
    monkeypatch.setenv("CHUNK_SIZE", "800")
    monkeypatch.setenv("CHUNK_OVERLAP", "150")
    monkeypatch.setenv("MASTER_ADMIN_KEY", "test-master-key")
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "20")
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    # Real environment variables beat the developer's .env file, so tests always see these values.
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("TOP_K", "5")
    get_settings.cache_clear()
    vectorstore._clients.clear()
    chat_limiter.reset()
    monkeypatch.setattr(embedder, "embed_passages", lambda texts: [fake_embedding(t) for t in texts])
    monkeypatch.setattr(embedder, "embed_query", fake_embedding)
    db.init_db()
    yield
    get_settings.cache_clear()
    vectorstore._clients.clear()


@pytest.fixture
def fake_llm(monkeypatch) -> FakeLLM:
    llm = FakeLLM()
    monkeypatch.setattr(generator, "call_llm", llm)
    return llm


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def bot_and_key() -> tuple[dict, str]:
    """A bot plus its raw admin key."""
    return create_bot_with_keys(name="Test Bot")


@pytest.fixture
def bot(bot_and_key) -> dict:
    return bot_and_key[0]


@pytest.fixture
def admin_headers(bot_and_key) -> dict:
    return {"X-Admin-Key": bot_and_key[1]}


@pytest.fixture
def handbook_pdf(tmp_path):
    """A 3-page fictional handbook PDF; leave policy is on page 2."""
    path = tmp_path / "hr-policy.pdf"
    pages = [
        "Welcome to Northwind Labs. This handbook explains how we work together.",
        "Leave policy. Employees get 18 days of paid leave per year. "
        "Unused leave can be carried forward up to 5 days.",
        "Reimbursements. Submit travel expense claims within 30 days with receipts.",
    ]
    with pymupdf.open() as pdf:
        for text in pages:
            page = pdf.new_page()
            page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=11)
        pdf.save(path)
    return path
