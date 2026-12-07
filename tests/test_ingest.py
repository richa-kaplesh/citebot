"""Tests for ingestion: PDF/text extraction, Chroma storage and failure handling."""

from app import db
from app.rag.ingest import ingest_document
from app.rag.vectorstore import get_collection


def test_pdf_is_ingested_with_page_metadata(bot, handbook_pdf):
    document = db.create_document(bot["id"], "hr-policy.pdf")
    ingest_document(bot["id"], document["id"], handbook_pdf, "hr-policy.pdf")

    stored = db.get_document(document["id"])
    assert stored["status"] == "ready"
    assert stored["pages"] == 3
    assert stored["chunks"] == 3

    records = get_collection(bot["id"]).get(include=["metadatas", "documents"])
    pages = sorted(m["page"] for m in records["metadatas"])
    assert pages == [1, 2, 3]
    assert all(m["filename"] == "hr-policy.pdf" for m in records["metadatas"])


def test_text_file_splits_pages_on_form_feed(bot, tmp_path):
    path = tmp_path / "menu.md"
    path.write_text("Page one about starters.\fPage two about desserts.", encoding="utf-8")
    document = db.create_document(bot["id"], "menu.md")
    ingest_document(bot["id"], document["id"], path, "menu.md")
    assert db.get_document(document["id"])["pages"] == 2


def test_unsupported_type_fails_without_raising(bot, tmp_path):
    path = tmp_path / "notes.docx"
    path.write_bytes(b"not really a docx")
    document = db.create_document(bot["id"], "notes.docx")
    ingest_document(bot["id"], document["id"], path, "notes.docx")

    stored = db.get_document(document["id"])
    assert stored["status"] == "failed"
    assert "Unsupported file type" in stored["error"]


def test_empty_file_is_marked_failed(bot, tmp_path):
    path = tmp_path / "empty.txt"
    path.write_text("   ", encoding="utf-8")
    document = db.create_document(bot["id"], "empty.txt")
    ingest_document(bot["id"], document["id"], path, "empty.txt")
    assert db.get_document(document["id"])["status"] == "failed"
