from app.rag.context_builder import build_context
from app.schemas.search import SearchResultItem


def _item(chunk_id: str, text: str, score: float, page: int = 1) -> SearchResultItem:
    return SearchResultItem(
        chunk_id=chunk_id,
        document_id="doc-1",
        document_name="guide.pdf",
        content=text,
        page_number=page,
        score=score,
    )


def test_context_builder_deduplicates_and_orders():
    results = [
        _item("c1", "Low score content", 0.4),
        _item("c2", "High score content", 0.9),
        _item("c2", "High score content", 0.85),  # duplicate chunk_id
        _item("c3", "  High   score content ", 0.8),  # duplicate normalized text
    ]
    ctx = build_context(results, max_context_chars=5000, min_score=0.3)
    assert len(ctx) == 2
    assert ctx[0].chunk_id == "c2"
    assert ctx[0].citation_id == 1
    assert ctx[1].chunk_id == "c1"
    assert ctx[1].citation_id == 2


def test_context_builder_respects_max_context_chars_and_min_score():
    results = [
        _item("c1", "A" * 60, 0.9),
        _item("c2", "B" * 60, 0.8),
        _item("c3", "Below floor", 0.1),
    ]
    ctx = build_context(results, max_context_chars=100, min_score=0.5)
    assert len(ctx) == 1
    assert ctx[0].chunk_id == "c1"
