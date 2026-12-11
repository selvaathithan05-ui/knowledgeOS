from app.rag.citation_service import extract_and_validate_citations
from app.rag.context_builder import CitedContextItem


def _ctx(cid: int, chunk_id: str) -> CitedContextItem:
    return CitedContextItem(
        citation_id=cid,
        chunk_id=chunk_id,
        document_id="doc-123",
        document_name="policy.pdf",
        page_number=cid,
        content=f"Evidence text for source {cid}.",
        score=0.9,
    )


def test_extract_and_validate_citations_strips_invalid_ids():
    context = [_ctx(1, "chunk-1"), _ctx(2, "chunk-2")]
    answer = "Qdrant uses cosine similarity [1]. Also note [99] and [2]."

    sanitized, citations, rejected = extract_and_validate_citations(answer, context)
    assert "[99]" not in sanitized
    assert "[1]" in sanitized
    assert "[2]" in sanitized
    assert rejected == [99]
    assert [c.citation_id for c in citations] == [1, 2]
    assert citations[0].document_name == "policy.pdf"
    assert citations[0].page_number == 1


def test_extract_citations_falls_back_when_no_inline_tags():
    context = [_ctx(1, "chunk-1")]
    sanitized, citations, rejected = extract_and_validate_citations("Plain grounded answer.", context)
    assert sanitized == "Plain grounded answer."
    assert rejected == []
    assert len(citations) == 1
    assert citations[0].chunk_id == "chunk-1"


def test_extract_citations_strict_mode_without_valid_tags():
    context = [_ctx(1, "chunk-1"), _ctx(2, "chunk-2")]
    sanitized, citations, rejected = extract_and_validate_citations(
        "Uncited answer referencing [99].",
        context,
        fallback_if_uncited=False,
    )
    assert sanitized == "Uncited answer referencing ."
    assert rejected == [99]
    assert citations == []
