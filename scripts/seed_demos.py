"""Create the 3 demo bots and ingest their fictional documents. Safe to run again.

- Bots are remembered in data/demo_keys.json (public keys only; served to the
  landing page by GET /api/demo/keys when DEMO_MODE=true).
- Admin keys are written to data/demo_admin_keys.json, which is never served,
  so you can log in to /admin as a demo bot.
- Re-running skips documents that are already ingested. Use --reset to
  delete and re-ingest them (e.g. after editing the demo docs).

Usage:  python scripts/seed_demos.py [--reset]
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # make `app` importable

from app import db  # noqa: E402
from app.bots import create_bot_with_keys  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.rag.ingest import ingest_document  # noqa: E402
from app.rag.vectorstore import delete_document_vectors  # noqa: E402
from build_demo_pdf import TARGET as HANDBOOK_PDF, build_pdf  # noqa: E402

DOCS_DIR = ROOT / "demo" / "docs"

DEMO_BOTS = {
    "hr": {
        "name": "Northwind Labs HR",
        "brand_color": "#0F766E",
        "welcome_message": "Hi! I'm the Northwind Labs HR assistant. Ask me about leave, remote work, expenses or any other policy.",
        "docs": ["northwind-handbook.pdf"],
        "suggestions": [
            "How many paid leave days do I get per year?",
            "What is the notice period for confirmed employees?",
            "What is the company's stock price today?",
        ],
    },
    "realestate": {
        "name": "Palm Grove Residences",
        "brand_color": "#B45309",
        "welcome_message": "Welcome to Palm Grove Residences! Ask me about homes, prices, amenities or the payment plan.",
        "docs": ["palm-grove-brochure.md"],
        "suggestions": [
            "What is the price of a 2 BHK?",
            "When is possession for Tower C?",
            "Do you have homes for sale in another city?",
        ],
    },
    "restaurant": {
        "name": "Saffron Table",
        "brand_color": "#BE123C",
        "welcome_message": "Namaste! I'm Saffron Table's assistant. Ask me about our menu, timings, reservations or delivery.",
        "docs": ["saffron-table-menu.md"],
        "suggestions": [
            "Which dishes are vegan?",
            "Do you deliver to Hillcrest, and what is the minimum order?",
            "What's the weather like tomorrow?",
        ],
    },
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def get_or_create_bot(slug: str, spec: dict, known: dict, admin_keys: dict) -> dict:
    """Reuse the demo bot if it still exists, otherwise create it and keep its admin key."""
    existing = known.get(slug)
    bot = db.get_bot(existing["bot_id"]) if existing else None
    if bot:
        print(f"[{slug}] using existing bot {bot['id']}")
        return bot
    bot, admin_key = create_bot_with_keys(
        name=spec["name"], brand_color=spec["brand_color"], welcome_message=spec["welcome_message"]
    )
    admin_keys[slug] = {"bot_id": bot["id"], "admin_key": admin_key}
    print(f"[{slug}] created bot {bot['id']}")
    return bot


def ingest_demo_docs(bot: dict, filenames: list[str], reset: bool) -> None:
    existing = {doc["filename"]: doc for doc in db.list_documents(bot["id"])}
    for filename in filenames:
        doc = existing.get(filename)
        if doc and doc["status"] == "ready" and not reset:
            print(f"    {filename}: already ingested")
            continue
        if doc:  # failed earlier, or --reset: remove the old copy first
            delete_document_vectors(bot["id"], doc["id"])
            db.delete_document(doc["id"])
        document = db.create_document(bot["id"], filename)
        ingest_document(bot["id"], document["id"], DOCS_DIR / filename, filename)
        result = db.get_document(document["id"])
        detail = f"{result['pages']} pages, {result['chunks']} chunks" if result["status"] == "ready" else result["error"]
        print(f"    {filename}: {result['status']} ({detail})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the 3 CiteBot demo bots.")
    parser.add_argument("--reset", action="store_true", help="Re-ingest demo documents")
    args = parser.parse_args()

    db.init_db()
    if not HANDBOOK_PDF.exists():
        build_pdf()

    data_dir = get_settings().data_path
    keys_path = data_dir / "demo_keys.json"
    admin_keys_path = data_dir / "demo_admin_keys.json"
    known = read_json(keys_path)
    admin_keys = read_json(admin_keys_path)

    public_keys = {}
    for slug, spec in DEMO_BOTS.items():
        bot = get_or_create_bot(slug, spec, known, admin_keys)
        ingest_demo_docs(bot, spec["docs"], args.reset)
        public_keys[slug] = {
            "bot_id": bot["id"],
            "name": bot["name"],
            "public_key": bot["public_key"],
            "suggestions": spec["suggestions"],
        }

    data_dir.mkdir(parents=True, exist_ok=True)
    keys_path.write_text(json.dumps(public_keys, indent=2), encoding="utf-8")
    admin_keys_path.write_text(json.dumps(admin_keys, indent=2), encoding="utf-8")
    print(f"\nWrote {keys_path}")
    print(f"Admin keys for /admin are in {admin_keys_path} (keep this file private).")
    if not get_settings().demo_mode:
        print("Note: set DEMO_MODE=true in .env so the landing page can load the demos.")


if __name__ == "__main__":
    main()
