"""Build demo/docs/northwind-handbook.pdf from the Markdown version, with PyMuPDF.

Each form-feed-separated page of the .md file becomes one PDF page, so the
page numbers the bot cites match in both formats. This lets the demo show the
PDF ingestion path. `seed_demos.py` runs this automatically if the PDF is missing.

Usage:  python scripts/build_demo_pdf.py
"""

import re
import sys
from pathlib import Path

import pymupdf

DOCS_DIR = Path(__file__).resolve().parent.parent / "demo" / "docs"
SOURCE = DOCS_DIR / "northwind-handbook.md"
TARGET = DOCS_DIR / "northwind-handbook.pdf"

PAGE_RECT = pymupdf.paper_rect("a4")
MARGIN = 56
FONT_SIZE = 10.5


def markdown_to_plain_text(markdown: str) -> str:
    """Drop Markdown syntax that would look odd in a PDF (headings marks, bold marks)."""
    text = re.sub(r"^#+\s*", "", markdown, flags=re.MULTILINE)
    return text.replace("**", "")


def build_pdf(source: Path = SOURCE, target: Path = TARGET) -> Path:
    pages = source.read_text(encoding="utf-8").split("\f")
    text_area = pymupdf.Rect(MARGIN, MARGIN, PAGE_RECT.width - MARGIN, PAGE_RECT.height - MARGIN)
    with pymupdf.open() as pdf:
        for page_number, page_text in enumerate(pages, start=1):
            page = pdf.new_page(width=PAGE_RECT.width, height=PAGE_RECT.height)
            leftover = page.insert_textbox(
                text_area, markdown_to_plain_text(page_text).strip(), fontsize=FONT_SIZE, fontname="helv"
            )
            if leftover < 0:
                raise ValueError(f"Page {page_number} of {source.name} does not fit on one PDF page")
        pdf.set_metadata({"title": "Northwind Labs - Employee Handbook (fictional demo)"})
        pdf.save(target)
    return target


if __name__ == "__main__":
    path = build_pdf()
    print(f"Wrote {path}")
    sys.exit(0)
