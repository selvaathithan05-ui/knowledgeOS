import uuid

import pytest

from app.services.extraction.pdf_extractor import ExtractedPage
from app.services.text_processing.chunker import build_deterministic_chunk_id, chunk_pages


def test_chunk_pages_ordering_and_overlap():
    text = " ".join(f"word{i}" for i in range(60))
    pages = [ExtractedPage(page_number=1, text=text)]
    chunks = chunk_pages(pages, chunk_size=100, chunk_overlap=20)

    assert len(chunks) > 1
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.page_number == 1 for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert all(c.content.strip() for c in chunks)


def test_chunk_pages_skips_empty_pages():
    pages = [
        ExtractedPage(page_number=1, text="   "),
        ExtractedPage(page_number=2, text="Actual content on page two."),
    ]
    chunks = chunk_pages(pages, chunk_size=100, chunk_overlap=10)
    assert len(chunks) == 1
    assert chunks[0].page_number == 2
    assert chunks[0].chunk_index == 0


def test_chunk_pages_invalid_params():
    pages = [ExtractedPage(page_number=1, text="hello")]
    with pytest.raises(ValueError):
        chunk_pages(pages, chunk_size=0, chunk_overlap=0)
    with pytest.raises(ValueError):
        chunk_pages(pages, chunk_size=50, chunk_overlap=50)


def test_deterministic_chunk_ids():
    doc_a = uuid.uuid4()
    doc_b = uuid.uuid4()
    pages = [ExtractedPage(page_number=1, text="Alpha beta gamma delta epsilon zeta eta theta.")]

    first = chunk_pages(pages, chunk_size=25, chunk_overlap=5, document_id=doc_a)
    second = chunk_pages(pages, chunk_size=25, chunk_overlap=5, document_id=doc_a)
    other_doc = chunk_pages(pages, chunk_size=25, chunk_overlap=5, document_id=doc_b)

    assert [c.chunk_id for c in first] == [c.chunk_id for c in second]
    assert all(uuid.UUID(c.chunk_id).version == 5 for c in first)
    assert {c.chunk_id for c in first}.isdisjoint({c.chunk_id for c in other_doc})

    # Different chunk index or different content must not collide
    id_idx0 = build_deterministic_chunk_id(doc_a, 0, "same content")
    id_idx1 = build_deterministic_chunk_id(doc_a, 1, "same content")
    id_mod = build_deterministic_chunk_id(doc_a, 0, "changed content")
    assert len({id_idx0, id_idx1, id_mod}) == 3
