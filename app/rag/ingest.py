"""Ingestion: file -> pages -> chunks -> embeddings -> Chroma.

`ingest_document` is the entry point. It never raises: any error is recorded on
the document row (`status=failed`, `error=...`) so a bad upload can't crash the
server. It is designed to run in a FastAPI background task or from a CLI script.
"""

import logging
import re
from pathlib import Path

import pymupdf

from app import db
from app.config import get_settings
from app.rag import embedder
from app.rag.chunker import chunk_pages
from app.rag.vectorstore import delete_document_vectors, get_collection

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}
UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._ -]+")
MAX_FILENAME_LENGTH = 100


def safe_filename(name: str) -> str:
    """Make an uploaded file name safe to display and store.

    Drops any directory part (e.g. `../../etc/passwd` -> `passwd`) and replaces
    unusual characters. The name is only used as a label: files are saved
    under a generated id, never under a user-supplied path.
    """
    name = name.replace("\\", "/").split("/")[-1]
    name = UNSAFE_FILENAME_CHARS.sub("_", name).strip(" .")
    if len(name) > MAX_FILENAME_LENGTH:
        extension = Path(name).suffix[:10]
        name = name[: MAX_FILENAME_LENGTH - len(extension)] + extension
    return name or "document"


def upload_path(bot_id: str, document_id: str, filename: str) -> Path:
    """Where an uploaded file is stored: data/uploads/<bot_id>/<document_id><ext>."""
    folder = get_settings().data_path / "uploads" / bot_id
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{document_id}{Path(filename).suffix.lower()}"


def check_file_allowed(filename: str, size_bytes: int) -> None:
    """Raise ValueError if the file type or size is not accepted."""
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValueError(f"Unsupported file type '{extension or '(none)'}'. Allowed: {allowed}")
    max_mb = get_settings().max_upload_mb
    if size_bytes > max_mb * 1024 * 1024:
        raise ValueError(f"File is larger than the {max_mb} MB limit")


def extract_pages(file_path: Path) -> list[str]:
    """Return the text of each page. TXT/MD files are one page unless they contain form feeds."""
    extension = file_path.suffix.lower()
    if extension == ".pdf":
        with pymupdf.open(file_path) as pdf:
            return [page.get_text() for page in pdf]
    text = file_path.read_text(encoding="utf-8", errors="replace")
    return text.split("\f")


def ingest_document(bot_id: str, document_id: str, file_path: Path, filename: str) -> None:
    """Extract, chunk, embed and store one document, then update its status row."""
    try:
        check_file_allowed(filename, file_path.stat().st_size)
        pages = extract_pages(file_path)
        settings = get_settings()
        chunks = chunk_pages(pages, settings.chunk_size, settings.chunk_overlap)
        if not chunks:
            raise ValueError("No text could be extracted (is it a scanned PDF?)")

        vectors = embedder.embed_passages([chunk.text for chunk in chunks])
        get_collection(bot_id).add(
            ids=[f"{document_id}:{chunk.chunk_index}" for chunk in chunks],
            documents=[chunk.text for chunk in chunks],
            embeddings=vectors,
            metadatas=[
                {
                    "document_id": document_id,
                    "filename": filename,
                    "page": chunk.page,
                    "chunk_index": chunk.chunk_index,
                }
                for chunk in chunks
            ],
        )
        if db.get_document(document_id) is None:
            # The document was deleted while we were processing it: don't leave orphan vectors.
            delete_document_vectors(bot_id, document_id)
            return
        db.mark_document_ready(document_id, pages=len(pages), chunks=len(chunks))
        logger.info("Ingested %s: %d pages, %d chunks", filename, len(pages), len(chunks))
    except Exception as error:  # noqa: BLE001 - we deliberately record every failure
        logger.exception("Ingestion failed for %s", filename)
        db.mark_document_failed(document_id, str(error))
