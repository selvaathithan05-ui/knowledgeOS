import uuid
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from qdrant_client.models import ScoredPoint

from app.evaluation.dataset import SAMPLE_EVAL_DATASET
from app.evaluation.metrics import evaluate_retrieval, precision_at_k, recall_at_k
from app.schemas.search import SearchFilters, SearchRequest
from app.services.embedding.provider import EmbeddingError
from app.services.search.filters import build_qdrant_filter
from app.services.search.result_formatter import format_search_results
from app.services.search.retrieval_service import RetrievalService


def _make_scored_point(chunk_id: str, doc_id: str, score: float, page: int = 1) -> ScoredPoint:
    return ScoredPoint(
        id=chunk_id,
        version=1,
        score=score,
        payload={
            "chunk_id": chunk_id,
            "document_id": doc_id,
            "original_filename": "architecture.pdf",
            "content": "KnowledgeOS uses Qdrant with cosine similarity.",
            "page_number": page,
            "chunk_index": 0,
            "char_count": 47,
        },
    )


def test_search_request_validation():
    with pytest.raises(ValidationError):
        SearchRequest(query="   ")
    with pytest.raises(ValidationError):
        SearchRequest(query="valid", top_k=0)
    with pytest.raises(ValidationError):
        SearchRequest(query="valid", top_k=100)


def test_build_qdrant_filter():
    assert build_qdrant_filter(None) is None
    assert build_qdrant_filter(SearchFilters()) is None

    doc_id = uuid.uuid4()
    ws_id = uuid.uuid4()
    flt = build_qdrant_filter(SearchFilters(document_id=doc_id, workspace_id=ws_id, file_type="PDF"))
    assert flt is not None
    assert len(flt.must) == 3


def test_format_search_results():
    doc_id = str(uuid.uuid4())
    points = [_make_scored_point("c1", doc_id, 0.9123456, page=2)]
    formatted = format_search_results(points)
    assert len(formatted) == 1
    assert formatted[0].chunk_id == "c1"
    assert formatted[0].document_id == doc_id
    assert formatted[0].document_name == "architecture.pdf"
    assert formatted[0].page_number == 2
    assert formatted[0].score == 0.912346


def test_retrieval_service_success_and_no_results():
    mock_provider = MagicMock()
    mock_provider.dimension = 3
    mock_provider.embed_text.return_value = [0.1, 0.2, 0.3]

    mock_qdrant = MagicMock()
    doc_id = str(uuid.uuid4())
    mock_qdrant.query_points.return_value.points = [_make_scored_point("c1", doc_id, 0.88)]

    service = RetrievalService(provider=mock_provider, qdrant_client=mock_qdrant)
    resp = service.search(SearchRequest(query="How does Qdrant work?", top_k=5, score_threshold=0.5))
    assert resp.total_results == 1
    assert resp.results[0].chunk_id == "c1"
    assert resp.execution_time_ms >= 0.0

    # No results case
    mock_qdrant.query_points.return_value.points = []
    empty_resp = service.search(SearchRequest(query="Unmatched query"))
    assert empty_resp.total_results == 0
    assert empty_resp.results == []


def test_retrieval_service_errors():
    mock_provider = MagicMock()
    mock_provider.dimension = 3
    mock_provider.embed_text.side_effect = EmbeddingError("API unavailable")

    service = RetrievalService(provider=mock_provider, qdrant_client=MagicMock())
    with pytest.raises(HTTPException) as exc_info:
        service.search(SearchRequest(query="test"))
    assert exc_info.value.status_code == 502

    # Dimension mismatch
    mock_provider.embed_text.side_effect = None
    mock_provider.embed_text.return_value = [0.1, 0.2]
    with pytest.raises(HTTPException) as exc_info:
        service.search(SearchRequest(query="test"))
    assert exc_info.value.status_code == 502

    # Qdrant connection failure
    mock_provider.embed_text.return_value = [0.1, 0.2, 0.3]
    mock_qdrant = MagicMock()
    mock_qdrant.query_points.side_effect = RuntimeError("Connection refused")
    service = RetrievalService(provider=mock_provider, qdrant_client=mock_qdrant)
    with pytest.raises(HTTPException) as exc_info:
        service.search(SearchRequest(query="test"))
    assert exc_info.value.status_code == 503


def test_evaluation_metrics():
    assert precision_at_k(["a", "b", "c"], {"a", "c"}, k=2) == 0.5
    assert recall_at_k(["a", "b", "c"], {"a", "c"}, k=2) == 0.5

    retrieved = [
        ["chunk-pdf-1", "other-1"],
        ["chunk-qdrant-1", "other-2"],
        ["other-3", "chunk-embed-retry-1"],
    ]
    report = evaluate_retrieval(SAMPLE_EVAL_DATASET, retrieved, k=2)
    assert report.total_queries == 3
    assert report.retrieval_success_rate == 1.0
    assert report.mean_precision_at_k == 0.5
    assert report.mean_recall_at_k == pytest.approx(0.8333, abs=1e-4)
