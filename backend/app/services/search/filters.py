import uuid
from qdrant_client.models import FieldCondition, Filter, MatchValue

from app.schemas.search import SearchFilters


def build_qdrant_filter(
    filters: SearchFilters | None,
    owner_id: uuid.UUID | None = None,
) -> Filter | None:
    """Convert SearchFilters and mandatory owner_id into a Qdrant Filter object."""
    conditions: list[FieldCondition] = []
    if owner_id is not None:
        conditions.append(
            FieldCondition(key="owner_id", match=MatchValue(value=str(owner_id)))
        )

    if filters:
        if filters.document_id is not None:
            conditions.append(
                FieldCondition(key="document_id", match=MatchValue(value=str(filters.document_id)))
            )
        if filters.workspace_id is not None:
            conditions.append(
                FieldCondition(key="workspace_id", match=MatchValue(value=str(filters.workspace_id)))
            )
        if filters.file_type:
            conditions.append(
                FieldCondition(key="file_type", match=MatchValue(value=filters.file_type.lower().strip()))
            )

    if not conditions:
        return None
    return Filter(must=conditions)
