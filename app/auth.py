"""Key generation, hashing, and the FastAPI header checks for admin routes.

Each bot has two keys:
- a public key (`pk_...`) that goes in the website snippet and is safe to expose;
- an admin key (`ak_...`) that manages the bot. Only its SHA-256 hash is stored,
  so the raw key is shown once at creation and can never be recovered.

There is also one MASTER_ADMIN_KEY (from `.env`) that is only used to create bots.
All key comparisons are constant-time (`hmac.compare_digest`).
"""

import hashlib
import hmac
import secrets

from fastapi import Header, HTTPException

from app import db
from app.config import get_settings

INVALID_KEY_MESSAGE = "Missing or invalid key."


def generate_public_key() -> str:
    return "pk_" + secrets.token_urlsafe(24)


def generate_admin_key() -> str:
    return "ak_" + secrets.token_urlsafe(32)


def hash_key(raw_key: str) -> str:
    """SHA-256 hex digest of a key. Used to store admin keys without keeping the raw value."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def keys_match(provided: str, expected: str) -> bool:
    """Compare two secrets in constant time so timing can't leak how much matched."""
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


# ---------- FastAPI dependencies ----------

def require_master_key(x_master_key: str = Header(default="")) -> None:
    """Allow the request only if `X-Master-Key` matches MASTER_ADMIN_KEY."""
    expected = get_settings().master_admin_key
    if not expected:
        raise HTTPException(status_code=503, detail="MASTER_ADMIN_KEY is not configured.")
    if not keys_match(x_master_key, expected):
        raise HTTPException(status_code=401, detail=INVALID_KEY_MESSAGE)


def require_bot_admin(bot_id: str, x_admin_key: str = Header(default="")) -> dict:
    """Return the bot if `X-Admin-Key` is that bot's admin key, otherwise 401.

    An unknown bot id also gives 401 (not 404), so the API doesn't reveal which ids exist.
    """
    bot = db.get_bot(bot_id)
    if bot is None or not keys_match(hash_key(x_admin_key), bot["admin_key_hash"]):
        raise HTTPException(status_code=401, detail=INVALID_KEY_MESSAGE)
    return bot
