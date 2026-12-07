"""SQLite storage for bots, documents and chat logs.

Only metadata lives here; the document text and embeddings live in ChromaDB
(see `app/rag/vectorstore.py`). Each helper opens a short-lived connection, which
keeps the code simple and is safe to use from FastAPI's worker threads.
"""

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from app.config import get_settings

DEFAULT_BRAND_COLOR = "#4F46E5"
DEFAULT_WELCOME_MESSAGE = "Hi! Ask me anything about our documents."

SCHEMA = """
CREATE TABLE IF NOT EXISTS bots (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    public_key       TEXT NOT NULL UNIQUE,
    admin_key_hash   TEXT NOT NULL,
    brand_color      TEXT NOT NULL DEFAULT '#4F46E5',
    logo_url         TEXT,
    welcome_message  TEXT NOT NULL,
    allowed_origins  TEXT NOT NULL DEFAULT '[]',
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    bot_id      TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
    filename    TEXT NOT NULL,
    pages       INTEGER NOT NULL DEFAULT 0,
    chunks      INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'processing',
    error       TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    bot_id      TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
    question    TEXT NOT NULL,
    answered    INTEGER NOT NULL,
    latency_ms  INTEGER NOT NULL,
    created_at  TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    """Open a connection whose rows behave like dicts (`row["name"]`)."""
    db_path = get_settings().db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create the tables if they don't exist yet. Safe to call on every start-up."""
    with connect() as conn:
        conn.executescript(SCHEMA)


def _bot_from_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    bot = dict(row)
    bot["allowed_origins"] = json.loads(bot["allowed_origins"])
    return bot


# ---------- bots ----------

def create_bot(
    name: str,
    public_key: str,
    admin_key_hash: str,
    brand_color: str = DEFAULT_BRAND_COLOR,
    welcome_message: str = DEFAULT_WELCOME_MESSAGE,
    logo_url: str | None = None,
    allowed_origins: list[str] | None = None,
) -> dict:
    """Insert a new bot and return it as a dict."""
    bot_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            """INSERT INTO bots (id, name, public_key, admin_key_hash, brand_color,
                                 logo_url, welcome_message, allowed_origins, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                bot_id, name, public_key, admin_key_hash, brand_color,
                logo_url, welcome_message, json.dumps(allowed_origins or []), _now(),
            ),
        )
    return get_bot(bot_id)


def get_bot(bot_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM bots WHERE id = ?", (bot_id,)).fetchone()
    return _bot_from_row(row)


def get_bot_by_public_key(public_key: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM bots WHERE public_key = ?", (public_key,)).fetchone()
    return _bot_from_row(row)


EDITABLE_BOT_FIELDS = {"name", "brand_color", "logo_url", "welcome_message", "allowed_origins"}


def update_bot(bot_id: str, changes: dict) -> dict | None:
    """Update the given branding/settings fields and return the updated bot."""
    changes = {key: value for key, value in changes.items() if key in EDITABLE_BOT_FIELDS}
    if "allowed_origins" in changes:
        changes["allowed_origins"] = json.dumps(changes["allowed_origins"])
    if changes:
        # Column names come from the EDITABLE_BOT_FIELDS whitelist above, never from user input.
        assignments = ", ".join(f"{column} = ?" for column in changes)
        with connect() as conn:
            conn.execute(f"UPDATE bots SET {assignments} WHERE id = ?", (*changes.values(), bot_id))
    return get_bot(bot_id)


# ---------- documents ----------

def create_document(bot_id: str, filename: str) -> dict:
    """Insert a document row in the `processing` state and return it."""
    document_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO documents (id, bot_id, filename, status, created_at) VALUES (?, ?, ?, 'processing', ?)",
            (document_id, bot_id, filename, _now()),
        )
    return get_document(document_id)


def get_document(document_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    return dict(row) if row else None


def list_documents(bot_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM documents WHERE bot_id = ? ORDER BY created_at DESC, filename", (bot_id,)
        ).fetchall()
    return [dict(row) for row in rows]


def delete_document(document_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))


def mark_document_ready(document_id: str, pages: int, chunks: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE documents SET status = 'ready', pages = ?, chunks = ?, error = NULL WHERE id = ?",
            (pages, chunks, document_id),
        )


def mark_document_failed(document_id: str, error: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE documents SET status = 'failed', error = ? WHERE id = ?",
            (error, document_id),
        )


# ---------- chat logs ----------

def log_chat(bot_id: str, question: str, answered: bool, latency_ms: int) -> None:
    """Record one question for the client's analytics (no answer text is stored)."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO chat_logs (bot_id, question, answered, latency_ms, created_at) VALUES (?, ?, ?, ?, ?)",
            (bot_id, question, int(answered), latency_ms, _now()),
        )


def get_chat_stats(bot_id: str, recent_unanswered_limit: int = 20) -> dict:
    """Totals for the Stats tab, plus the latest questions the documents couldn't answer."""
    with connect() as conn:
        totals = conn.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(answered), 0) AS answered FROM chat_logs WHERE bot_id = ?",
            (bot_id,),
        ).fetchone()
        unanswered = conn.execute(
            """SELECT question, created_at FROM chat_logs
               WHERE bot_id = ? AND answered = 0
               ORDER BY id DESC LIMIT ?""",
            (bot_id, recent_unanswered_limit),
        ).fetchall()
    total, answered = totals["total"], totals["answered"]
    return {
        "total_chats": total,
        "answered_percent": round(100 * answered / total, 1) if total else 0.0,
        "recent_unanswered": [dict(row) for row in unanswered],
    }
