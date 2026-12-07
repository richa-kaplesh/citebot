"""Page-aware text chunking.

Each page is chunked on its own, so every chunk remembers which page it came
from; that page number is what the bot later cites. Chunks are about
`chunk_size` characters, broken at paragraph boundaries where possible, then at
sentence boundaries, and only as a last resort mid-text. Consecutive chunks on a
page share roughly `overlap` characters so a fact split across a boundary is
still found.
"""

import re
from dataclasses import dataclass

PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")

# Separators used when gluing pieces back together.
PARAGRAPH_SEP = "\n\n"
SENTENCE_SEP = " "
NO_SEP = ""


@dataclass
class Chunk:
    text: str
    page: int          # 1-based page number in the source file
    chunk_index: int   # position of the chunk within the whole document


def chunk_pages(pages: list[str], chunk_size: int, overlap: int) -> list[Chunk]:
    """Split a list of page texts into chunks, keeping each chunk's page number."""
    chunks: list[Chunk] = []
    for page_number, page_text in enumerate(pages, start=1):
        for text in split_text(page_text, chunk_size, overlap):
            chunks.append(Chunk(text=text, page=page_number, chunk_index=len(chunks)))
    return chunks


def split_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Split one page of text into chunks of at most `chunk_size` characters."""
    pieces = _split_into_pieces(text, chunk_size)
    chunks: list[str] = []
    current = ""

    for piece, separator in pieces:
        if current and len(current) + len(separator) + len(piece) > chunk_size:
            chunks.append(current)
            current = _overlap_tail(current, overlap)
            separator = SENTENCE_SEP
            # Drop the overlap if keeping it would make the next chunk too long.
            if len(current) + len(separator) + len(piece) > chunk_size:
                current = ""
        current = current + separator + piece if current else piece

    if current.strip():
        chunks.append(current)
    return chunks


def _split_into_pieces(text: str, chunk_size: int) -> list[tuple[str, str]]:
    """Break text into (piece, separator_before_it) pairs, each piece <= chunk_size.

    Paragraphs are kept whole when they fit; otherwise they are split into
    sentences; sentences that are still too long are cut into fixed-size slices.
    """
    pieces: list[tuple[str, str]] = []
    for paragraph in PARAGRAPH_BREAK.split(text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= chunk_size:
            pieces.append((paragraph, PARAGRAPH_SEP))
            continue
        separator = PARAGRAPH_SEP
        for sentence in SENTENCE_BREAK.split(paragraph):
            for start in range(0, len(sentence), chunk_size):
                pieces.append((sentence[start:start + chunk_size], separator))
                separator = NO_SEP
            separator = SENTENCE_SEP
    return pieces


def _overlap_tail(text: str, overlap: int) -> str:
    """Return the last ~`overlap` characters of `text`, starting at a word boundary."""
    if overlap <= 0 or len(text) <= overlap:
        return "" if overlap <= 0 else text
    tail = text[-overlap:]
    first_space = tail.find(" ")
    if first_space != -1:
        tail = tail[first_space + 1:]
    return tail.strip()
