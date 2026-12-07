"""CLI: create a bot, optionally ingest documents into it, and print its keys + embed snippet.

Examples (run from the project root):
    python scripts/create_bot.py --name "Acme Help"
    python scripts/create_bot.py --name "Acme Help" --docs handbook.pdf faq.md

The admin key is printed once and only its hash is stored, so save it.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # make `app` importable

from app import db  # noqa: E402
from app.bots import create_bot_with_keys, embed_snippet  # noqa: E402
from app.db import DEFAULT_BRAND_COLOR, DEFAULT_WELCOME_MESSAGE  # noqa: E402
from app.rag.ingest import ingest_document  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a CiteBot bot.")
    parser.add_argument("--name", required=True, help="Bot name shown in the widget header")
    parser.add_argument("--color", default=DEFAULT_BRAND_COLOR, help="Brand color, e.g. #4F46E5")
    parser.add_argument("--welcome", default=DEFAULT_WELCOME_MESSAGE, help="First message the bot shows")
    parser.add_argument("--origins", nargs="*", default=[], help="Allowed website origins (empty = any)")
    parser.add_argument("--docs", nargs="*", default=[], type=Path, help="PDF/TXT/MD files to ingest")
    return parser.parse_args()


def ingest_files(bot_id: str, paths: list[Path]) -> None:
    """Ingest each file synchronously and print its result."""
    for path in paths:
        if not path.is_file():
            print(f"  [failed] {path}: file not found")
            continue
        document = db.create_document(bot_id, path.name)
        print(f"  ingesting {path.name}")
        ingest_document(bot_id, document["id"], path, path.name)
        result = db.get_document(document["id"])
        if result["status"] == "ready":
            print(f"  [ok] {path.name}: {result['pages']} pages, {result['chunks']} chunks")
        else:
            print(f"  [failed] {path.name}: {result['error']}")


def main() -> None:
    args = parse_args()
    db.init_db()
    bot, admin_key = create_bot_with_keys(
        name=args.name,
        brand_color=args.color,
        welcome_message=args.welcome,
        allowed_origins=args.origins,
    )

    print(f"\nBot created: {bot['name']}")
    print(f"  id:         {bot['id']}")
    print(f"  public_key: {bot['public_key']}")
    print(f"  admin_key:  {admin_key}   <- shown once, save it now")

    if args.docs:
        print("\nDocuments:")
        ingest_files(bot["id"], args.docs)

    print("\nEmbed snippet:")
    print(f"  {embed_snippet(bot['public_key'])}\n")


if __name__ == "__main__":
    main()
