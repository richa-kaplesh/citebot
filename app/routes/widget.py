"""Public endpoints used by the embeddable widget and the demo landing page.

- `GET /api/widget/config?key=pk_...` returns the bot's branding (no secrets).
- `GET /api/demo/keys` returns the demo bots' public keys, only when DEMO_MODE=true.
"""

import json

from fastapi import APIRouter, HTTPException

from app import db
from app.config import get_settings

router = APIRouter()


@router.get("/api/widget/config")
def widget_config(key: str) -> dict:
    bot = db.get_bot_by_public_key(key)
    if bot is None:
        raise HTTPException(status_code=404, detail="Unknown bot key.")
    return {
        "name": bot["name"],
        "brand_color": bot["brand_color"],
        "logo_url": bot["logo_url"],
        "welcome_message": bot["welcome_message"],
    }


@router.get("/api/demo/keys")
def demo_keys() -> dict:
    """Public keys of the demo bots written by scripts/seed_demos.py."""
    settings = get_settings()
    keys_file = settings.data_path / "demo_keys.json"
    if not settings.demo_mode or not keys_file.exists():
        raise HTTPException(status_code=404, detail="Demo mode is off or demos are not seeded.")
    return json.loads(keys_file.read_text(encoding="utf-8"))
