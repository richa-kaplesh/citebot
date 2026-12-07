"""Bot creation and presentation helpers shared by the API and the CLI scripts.

`create_bot_with_keys` makes fresh keys, stores only the admin key's hash, and
returns the raw admin key so the caller can show it once.
"""

import re

from app import auth, db
from app.config import get_settings

ORIGIN_PATTERN = re.compile(r"^https?://[^/\s]+$")


def normalize_origin(origin: str) -> str:
    """`https://Example.com/` -> `https://example.com`, the form browsers send in `Origin`."""
    return origin.strip().rstrip("/").lower()


def is_valid_origin(origin: str) -> bool:
    return bool(ORIGIN_PATTERN.match(origin))


def create_bot_with_keys(
    name: str,
    brand_color: str = db.DEFAULT_BRAND_COLOR,
    welcome_message: str = db.DEFAULT_WELCOME_MESSAGE,
    allowed_origins: list[str] | None = None,
    logo_url: str | None = None,
) -> tuple[dict, str]:
    """Create a bot and return `(bot, raw_admin_key)`."""
    admin_key = auth.generate_admin_key()
    bot = db.create_bot(
        name=name,
        public_key=auth.generate_public_key(),
        admin_key_hash=auth.hash_key(admin_key),
        brand_color=brand_color,
        welcome_message=welcome_message,
        allowed_origins=[normalize_origin(origin) for origin in allowed_origins or []],
        logo_url=logo_url,
    )
    return bot, admin_key


def embed_snippet(public_key: str) -> str:
    """The one line a client pastes into their website."""
    base_url = get_settings().public_base_url.rstrip("/")
    return f'<script src="{base_url}/widget.js" data-bot-key="{public_key}" defer></script>'


def public_bot_view(bot: dict) -> dict:
    """Bot settings safe to return to its admin (never includes the key hash)."""
    return {
        "id": bot["id"],
        "name": bot["name"],
        "public_key": bot["public_key"],
        "brand_color": bot["brand_color"],
        "logo_url": bot["logo_url"],
        "welcome_message": bot["welcome_message"],
        "allowed_origins": bot["allowed_origins"],
        "created_at": bot["created_at"],
        "embed_snippet": embed_snippet(bot["public_key"]),
    }
