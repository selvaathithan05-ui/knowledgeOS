import json
from functools import lru_cache
import uuid
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    HasIdCondition,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from app.core.config import settings
from app.core.logging import get_logger
from app.schemas.document import DocumentChunk

logger = get_logger(__name__)


class VectorStoreError(Exception):
    """Raised when a Qdrant vector store operation fails unexpectedly."""


@lru_cache
def get_qdrant_client() -> QdrantClient:
    """Return a reusable QdrantClient configured from application settings."""
    return QdrantClient(
        url=settings.QDRANT_URL,
        api_key=settings.QDRANT_API_KEY,
        timeout=settings.QDRANT_TIMEOUT,
    )


def check_qdrant_connection() -> bool:
    """Verify Qdrant server connectivity without exposing credentials."""
    try:
        client = get_qdrant_client()
        client.get_collections()
        return True
    except (UnexpectedResponse, Exception) as exc:
        logger.warning("Qdrant connectivity check failed: %s", exc.__class__.__name__)
        return False


def ensure_collection_exists(
    vector_size: int,
    collection_name: str | None = None,
    client: QdrantClient | None = None,
) -> str:
    """Create the Qdrant collection if it does not already exist."""
    target_collection = collection_name or settings.QDRANT_COLLECTION_NAME
    qdrant = client or get_qdrant_client()

    existing = {c.name for c in qdrant.get_collections().collections}
    if target_collection not in existing:
        qdrant.create_collection(
            collection_name=target_collection,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )
        logger.info("Created Qdrant collection '%s' (size=%d, distance=COSINE).", target_collection, vector_size)
        for field_name in ("owner_id", "document_id", "workspace_id", "file_type"):
            qdrant.create_payload_index(
                collection_name=target_collection,
                field_name=field_name,
                field_schema=PayloadSchemaType.KEYWORD,
            )
    return target_collection


def upsert_document_chunks(
    document_id: uuid.UUID,
    original_filename: str,
    chunks: list[DocumentChunk],
    vectors: list[list[float]],
    collection_name: str | None = None,
    client: QdrantClient | None = None,
    owner_id: uuid.UUID | None = None,
    workspace_id: uuid.UUID | None = None,
    file_type: str | None = None,
) -> int:
    """Upsert chunk vectors and metadata payloads (including owner_id) into Qdrant."""
    if len(chunks) != len(vectors):
        raise ValueError("Number of chunks must match number of vectors.")
    if not chunks:
        return 0

    target_collection = collection_name or settings.QDRANT_COLLECTION_NAME
    qdrant = client or get_qdrant_client()

    points = []
    for chunk, vector in zip(chunks, vectors):
        payload: dict = {
            "document_id": str(document_id),
            "original_filename": original_filename,
            "chunk_id": chunk.chunk_id,
            "chunk_index": chunk.chunk_index,
            "page_number": chunk.page_number,
            "char_count": chunk.char_count,
            "content": chunk.content,
        }
        if owner_id is not None:
            payload["owner_id"] = str(owner_id)
        if workspace_id is not None:
            payload["workspace_id"] = str(workspace_id)
        if file_type:
            payload["file_type"] = file_type
        points.append(PointStruct(id=chunk.chunk_id, vector=vector, payload=payload))

    try:
        qdrant.upsert(collection_name=target_collection, points=points)
    except UnexpectedResponse as exc:
        raise VectorStoreError(
            f"Vector store upsert failed for document={document_id}: HTTP {getattr(exc, 'status_code', 'error')}."
        ) from exc
    except Exception as exc:
        raise VectorStoreError(
            f"Vector store upsert failed for document={document_id}: {exc.__class__.__name__}."
        ) from exc
    return len(points)


def search_similar_chunks(
    query_vector: list[float],
    top_k: int = 5,
    score_threshold: float | None = None,
    query_filter=None,
    collection_name: str | None = None,
    client: QdrantClient | None = None,
):
    """Run vector similarity search against Qdrant using query_points."""
    target_collection = collection_name or settings.QDRANT_COLLECTION_NAME
    qdrant = client or get_qdrant_client()

    response = qdrant.query_points(
        collection_name=target_collection,
        query=query_vector,
        limit=top_k,
        score_threshold=score_threshold if score_threshold and score_threshold > 0.0 else None,
        query_filter=query_filter,
        with_payload=True,
    )
    return response.points


def _build_document_owner_conditions(
    document_id: uuid.UUID,
    owner_id: uuid.UUID | None = None,
) -> list[FieldCondition]:
    conditions = [
        FieldCondition(key="document_id", match=MatchValue(value=str(document_id)))
    ]
    if owner_id is not None:
        conditions.append(
            FieldCondition(key="owner_id", match=MatchValue(value=str(owner_id)))
        )
    return conditions


def _is_missing_collection_404(exc: UnexpectedResponse, collection_name: str) -> bool:
    """Return True ONLY when a 404 response identifies the expected missing Qdrant collection."""
    if getattr(exc, "status_code", None) != 404:
        return False
    raw = getattr(exc, "content", b"") or b""
    text = raw.decode("utf-8", errors="ignore") if isinstance(raw, (bytes, bytearray)) else str(raw)
    detail = text
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            status_obj = parsed.get("status")
            if isinstance(status_obj, dict) and isinstance(status_obj.get("error"), str):
                detail = status_obj["error"]
            elif isinstance(parsed.get("detail"), str):
                detail = parsed["detail"]
    except (ValueError, TypeError):
        pass

    lower = detail.lower()
    if "collection" not in lower:
        return False
    has_missing_phrase = (
        "doesn't exist" in lower
        or "does not exist" in lower
        or "not found" in lower
    )
    if not has_missing_phrase:
        return False
    if collection_name:
        return collection_name.lower() in lower
    return True


def _delete_by_filter(
    points_filter: Filter,
    collection_name: str | None = None,
    client: QdrantClient | None = None,
    context_label: str = "document",
) -> bool:
    """Execute Qdrant filter deletion, treating only confirmed missing-collection 404s as empty."""
    target_collection = collection_name or settings.QDRANT_COLLECTION_NAME
    qdrant = client or get_qdrant_client()

    try:
        qdrant.delete(
            collection_name=target_collection,
            points_selector=FilterSelector(filter=points_filter),
        )
        return True
    except UnexpectedResponse as exc:
        if _is_missing_collection_404(exc, target_collection):
            logger.info(
                "Qdrant collection '%s' does not exist during cleanup (%s); treating as empty.",
                target_collection,
                context_label,
            )
            return True
        logger.warning(
            "Qdrant deletion failed (%s): %s (status=%s)",
            context_label,
            exc.__class__.__name__,
            getattr(exc, "status_code", None),
        )
        raise VectorStoreError(
            f"Vector store deletion failed ({context_label}): HTTP {getattr(exc, 'status_code', 'error')}."
        ) from exc
    except Exception as exc:
        logger.warning(
            "Qdrant deletion failed (%s): %s",
            context_label,
            exc.__class__.__name__,
        )
        raise VectorStoreError(
            f"Vector store deletion failed ({context_label}): {exc.__class__.__name__}."
        ) from exc


def snapshot_document_vectors(
    document_id: uuid.UUID,
    owner_id: uuid.UUID | None = None,
    collection_name: str | None = None,
    client: QdrantClient | None = None,
) -> list[PointStruct]:
    """Capture existing vectors and payloads for a document before re-embedding mutation."""
    target_collection = collection_name or settings.QDRANT_COLLECTION_NAME
    qdrant = client or get_qdrant_client()
    scroll_filter = Filter(
        must=_build_document_owner_conditions(document_id=document_id, owner_id=owner_id)
    )
    points: list[PointStruct] = []
    offset = None

    try:
        while True:
            records, next_offset = qdrant.scroll(
                collection_name=target_collection,
                scroll_filter=scroll_filter,
                limit=100,
                offset=offset,
                with_payload=True,
                with_vectors=True,
            )
            for rec in records:
                if rec.vector is not None:
                    points.append(
                        PointStruct(
                            id=rec.id,
                            vector=rec.vector,
                            payload=dict(rec.payload or {}),
                        )
                    )
            if next_offset is None or not records:
                break
            offset = next_offset
        return points
    except UnexpectedResponse as exc:
        if _is_missing_collection_404(exc, target_collection):
            return []
        raise VectorStoreError(
            f"Failed to snapshot vectors for document={document_id}: HTTP {getattr(exc, 'status_code', 'error')}."
        ) from exc
    except Exception as exc:
        raise VectorStoreError(
            f"Failed to snapshot vectors for document={document_id}: {exc.__class__.__name__}."
        ) from exc


def restore_document_vectors(
    points: list[PointStruct],
    collection_name: str | None = None,
    client: QdrantClient | None = None,
    batch_size: int | None = None,
) -> int:
    """Restore snapshotted PointStruct entries in bounded batches after a failed re-embedding."""
    if not points:
        return 0
    target_collection = collection_name or settings.QDRANT_COLLECTION_NAME
    qdrant = client or get_qdrant_client()
    resolved_batch_size = batch_size if batch_size is not None else settings.EMBEDDING_BATCH_SIZE
    if resolved_batch_size <= 0:
        resolved_batch_size = 32

    restored_count = 0
    total_points = len(points)
    for start in range(0, total_points, resolved_batch_size):
        batch = points[start : start + resolved_batch_size]
        try:
            qdrant.upsert(collection_name=target_collection, points=batch)
            restored_count += len(batch)
        except UnexpectedResponse as exc:
            status_code = getattr(exc, "status_code", "error")
            if restored_count > 0:
                raise VectorStoreError(
                    f"Incomplete vector restoration ({restored_count} of {total_points} restored): HTTP {status_code}."
                ) from exc
            raise VectorStoreError(
                f"Failed to restore previous vectors (0 of {total_points} restored): HTTP {status_code}."
            ) from exc
        except Exception as exc:
            if restored_count > 0:
                raise VectorStoreError(
                    f"Incomplete vector restoration ({restored_count} of {total_points} restored): {exc.__class__.__name__}."
                ) from exc
            raise VectorStoreError(
                f"Failed to restore previous vectors (0 of {total_points} restored): {exc.__class__.__name__}."
            ) from exc
    return restored_count


def delete_document_vectors(
    document_id: uuid.UUID,
    owner_id: uuid.UUID | None = None,
    collection_name: str | None = None,
    client: QdrantClient | None = None,
) -> bool:
    """Delete Qdrant points matching document_id and owner_id safely.

    Returns True when points (or an already-empty vector set / missing collection) are cleaned up.
    Raises VectorStoreError on Qdrant transport or server errors.
    """
    conditions = _build_document_owner_conditions(document_id=document_id, owner_id=owner_id)
    return _delete_by_filter(
        points_filter=Filter(must=conditions),
        collection_name=collection_name,
        client=client,
        context_label=f"document={document_id}",
    )


def delete_document_point_ids(
    document_id: uuid.UUID,
    point_ids: list[str],
    owner_id: uuid.UUID | None = None,
    collection_name: str | None = None,
    client: QdrantClient | None = None,
) -> bool:
    """Delete specific Qdrant point IDs scoped to document_id and owner_id."""
    if not point_ids:
        return True
    conditions = _build_document_owner_conditions(document_id=document_id, owner_id=owner_id)
    conditions.append(HasIdCondition(has_id=list(point_ids)))
    return _delete_by_filter(
        points_filter=Filter(must=conditions),
        collection_name=collection_name,
        client=client,
        context_label=f"partial-cleanup document={document_id}",
    )


def prune_obsolete_document_vectors(
    document_id: uuid.UUID,
    keep_point_ids: list[str],
    owner_id: uuid.UUID | None = None,
    collection_name: str | None = None,
    client: QdrantClient | None = None,
) -> bool:
    """Delete any Qdrant points for document_id/owner_id not in keep_point_ids."""
    conditions = _build_document_owner_conditions(document_id=document_id, owner_id=owner_id)
    points_filter = (
        Filter(must=conditions, must_not=[HasIdCondition(has_id=list(keep_point_ids))])
        if keep_point_ids
        else Filter(must=conditions)
    )
    return _delete_by_filter(
        points_filter=points_filter,
        collection_name=collection_name,
        client=client,
        context_label=f"prune-obsolete document={document_id}",
    )
