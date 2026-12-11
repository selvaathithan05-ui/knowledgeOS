import time
import uuid
from fastapi import HTTPException, status

from app.core.logging import get_logger
from app.schemas.search import SearchRequest, SearchResponse
from app.services.embedding.provider import EmbeddingError, EmbeddingProvider, get_embedding_provider
from app.services.qdrant_service import search_similar_chunks
from app.services.search.filters import build_qdrant_filter
from app.services.search.result_formatter import format_search_results

logger = get_logger(__name__)


class RetrievalService:
    """Coordinates query embedding, Qdrant similarity search, and result formatting."""

    def __init__(self, provider: EmbeddingProvider | None = None, qdrant_client=None) -> None:
        self._provider = provider
        self._qdrant_client = qdrant_client

    def _get_provider(self) -> EmbeddingProvider:
        return self._provider or get_embedding_provider()

    def search(self, request: SearchRequest, owner_id: uuid.UUID | None = None) -> SearchResponse:
        """Execute semantic search for a validated SearchRequest scoped to owner_id."""
        start_time = time.perf_counter()

        try:
            provider = self._get_provider()
            query_vector = provider.embed_text(request.query, task_type="RETRIEVAL_QUERY")
        except EmbeddingError as exc:
            logger.warning("Query embedding failed: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        if len(query_vector) != provider.dimension:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Query vector dimension mismatch: expected {provider.dimension}, got {len(query_vector)}.",
            )

        qdrant_filter = build_qdrant_filter(request.filters, owner_id=owner_id)

        try:
            points = search_similar_chunks(
                query_vector=query_vector,
                top_k=request.top_k,
                score_threshold=request.score_threshold,
                query_filter=qdrant_filter,
                client=self._qdrant_client,
            )
        except Exception as exc:
            logger.warning("Qdrant search failed: %s", exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Vector search service is currently unavailable.",
            ) from exc

        formatted = format_search_results(points)
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)

        return SearchResponse(
            query=request.query,
            total_results=len(formatted),
            top_k=request.top_k,
            score_threshold=request.score_threshold,
            execution_time_ms=elapsed_ms,
            results=formatted,
        )
