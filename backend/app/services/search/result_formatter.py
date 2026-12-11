from qdrant_client.models import ScoredPoint

from app.schemas.search import SearchResultItem


def format_search_results(points: list[ScoredPoint]) -> list[SearchResultItem]:
    """Format Qdrant ScoredPoint objects into clean SearchResultItem responses."""
    results: list[SearchResultItem] = []
    for point in points:
        payload = point.payload or {}
        results.append(
            SearchResultItem(
                chunk_id=str(payload.get("chunk_id") or point.id),
                document_id=str(payload.get("document_id", "")),
                document_name=str(payload.get("original_filename", "unknown")),
                content=str(payload.get("content", "")),
                page_number=payload.get("page_number"),
                chunk_index=payload.get("chunk_index"),
                score=round(float(point.score), 6),
                metadata={
                    k: v
                    for k, v in payload.items()
                    if k not in {"content", "chunk_id", "document_id", "original_filename", "page_number", "chunk_index"}
                },
            )
        )
    return results
