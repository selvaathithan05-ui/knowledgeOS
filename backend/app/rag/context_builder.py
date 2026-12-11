from dataclasses import dataclass

from app.core.config import settings
from app.schemas.search import SearchResultItem


@dataclass(frozen=True)
class CitedContextItem:
    """A selected, deduplicated chunk assigned a deterministic citation_id."""

    citation_id: int
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int | None
    content: str
    score: float


def build_context(
    results: list[SearchResultItem],
    max_context_chars: int | None = None,
    min_score: float | None = None,
) -> list[CitedContextItem]:
    """Select, deduplicate, order, and budget retrieved chunks for LLM prompting."""
    char_budget = (
        max_context_chars
        if max_context_chars is not None
        else settings.RAG_MAX_CONTEXT_CHARS
    )
    score_floor = min_score if min_score is not None else 0.0

    # Order highest similarity score first, preserving original relative order on ties
    ordered = sorted(results, key=lambda r: r.score, reverse=True)

    seen_chunk_ids: set[str] = set()
    seen_texts: set[str] = set()
    selected: list[CitedContextItem] = []
    used_chars = 0

    for item in ordered:
        if item.score < score_floor:
            continue
        cleaned_content = item.content.strip()
        if not cleaned_content:
            continue

        norm_text = " ".join(cleaned_content.split()).lower()
        if item.chunk_id in seen_chunk_ids or norm_text in seen_texts:
            continue

        # Enforce context character budget; always allow at least 1 chunk capped to budget
        if selected and used_chars + len(cleaned_content) > char_budget:
            continue

        content_slice = (
            cleaned_content[:char_budget]
            if len(cleaned_content) > char_budget
            else cleaned_content
        )

        seen_chunk_ids.add(item.chunk_id)
        seen_texts.add(norm_text)
        citation_id = len(selected) + 1
        selected.append(
            CitedContextItem(
                citation_id=citation_id,
                chunk_id=item.chunk_id,
                document_id=item.document_id,
                document_name=item.document_name,
                page_number=item.page_number,
                content=content_slice,
                score=item.score,
            )
        )
        used_chars += len(content_slice)

    return selected
