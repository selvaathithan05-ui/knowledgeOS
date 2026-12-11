import re

from app.rag.context_builder import CitedContextItem
from app.schemas.rag import SourceCitation

_CITATION_TAG_RE = re.compile(r"\[(\d+)\]")


def extract_and_validate_citations(
    answer_text: str,
    context_items: list[CitedContextItem],
    fallback_if_uncited: bool = True,
) -> tuple[str, list[SourceCitation], list[int]]:
    """Validate inline citations against supplied context items.

    - Rejects/strips any bracketed citation IDs not present in `context_items`
      so the LLM cannot fabricate source references.
    - Returns (sanitized_answer, structured_citations, rejected_ids).
    - When `fallback_if_uncited` is True (legacy direct helper behavior), attaches all
      supplied context items if no valid inline citation tags appear. When False, returns
      only citations explicitly supported by valid `[N]` tags.
    """
    valid_map: dict[int, CitedContextItem] = {
        item.citation_id: item for item in context_items
    }
    rejected_ids: list[int] = []
    valid_cited_ids: list[int] = []

    def _replace_tag(match: re.Match[str]) -> str:
        cid = int(match.group(1))
        if cid in valid_map:
            if cid not in valid_cited_ids:
                valid_cited_ids.append(cid)
            return match.group(0)
        if cid not in rejected_ids:
            rejected_ids.append(cid)
        return ""

    sanitized = _CITATION_TAG_RE.sub(_replace_tag, answer_text)
    sanitized = re.sub(r" {2,}", " ", sanitized).strip()

    if valid_cited_ids:
        chosen_ids = valid_cited_ids
    elif fallback_if_uncited:
        chosen_ids = list(valid_map.keys())
    else:
        chosen_ids = []

    citations = [
        SourceCitation(
            citation_id=valid_map[cid].citation_id,
            document_id=valid_map[cid].document_id,
            document_name=valid_map[cid].document_name,
            chunk_id=valid_map[cid].chunk_id,
            page_number=valid_map[cid].page_number,
            supporting_text=valid_map[cid].content,
            score=valid_map[cid].score,
        )
        for cid in chosen_ids
        if cid in valid_map
    ]

    return sanitized, citations, rejected_ids
