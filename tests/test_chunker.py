"""Tests for page-aware chunking."""

from app.rag.chunker import chunk_pages, split_text


def test_each_chunk_keeps_its_page_number():
    pages = ["First page text.", "", "Third page text."]
    chunks = chunk_pages(pages, chunk_size=100, overlap=20)
    assert [(c.page, c.text) for c in chunks] == [(1, "First page text."), (3, "Third page text.")]
    assert [c.chunk_index for c in chunks] == [0, 1]


def test_chunks_never_exceed_chunk_size():
    text = " ".join(f"Sentence number {i} is here." for i in range(200))
    chunks = split_text(text, chunk_size=120, overlap=30)
    assert len(chunks) > 1
    assert all(len(chunk) <= 120 for chunk in chunks)


def test_consecutive_chunks_overlap():
    text = " ".join(f"Sentence number {i} is here." for i in range(50))
    chunks = split_text(text, chunk_size=120, overlap=40)
    for previous, current in zip(chunks, chunks[1:]):
        first_words = " ".join(current.split()[:3])
        assert first_words in previous


def test_prefers_paragraph_boundaries():
    paragraph_a = "A" * 60
    paragraph_b = "B" * 60
    chunks = split_text(f"{paragraph_a}\n\n{paragraph_b}", chunk_size=100, overlap=0)
    assert chunks == [paragraph_a, paragraph_b]


def test_very_long_word_is_hard_split():
    chunks = split_text("x" * 250, chunk_size=100, overlap=0)
    assert [len(c) for c in chunks] == [100, 100, 50]
