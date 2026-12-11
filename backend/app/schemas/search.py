import uuid
from pydantic import BaseModel, Field, field_validator

from app.core.config import settings


class SearchFilters(BaseModel):
    """Optional metadata filters for semantic search."""

    document_id: uuid.UUID | None = None
    workspace_id: uuid.UUID | None = None
    file_type: str | None = Field(default=None, description="Filter by file type, e.g. 'pdf' or 'txt'.")


class SearchRequest(BaseModel):
    """Request payload for POST /api/v1/search."""

    query: str = Field(..., min_length=1, max_length=2000, description="Natural-language search query.")
    top_k: int = Field(
        default=settings.SEARCH_DEFAULT_TOP_K,
        ge=1,
        le=settings.SEARCH_MAX_TOP_K,
        description="Maximum number of results to return.",
    )
    score_threshold: float | None = Field(
        default=settings.SEARCH_DEFAULT_SCORE_THRESHOLD,
        ge=0.0,
        le=1.0,
        description="Minimum similarity score threshold (0.0 to 1.0).",
    )
    filters: SearchFilters | None = None

    @field_validator("query")
    @classmethod
    def query_must_not_be_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Query must not be empty or whitespace-only.")
        return stripped


class SearchResultItem(BaseModel):
    """Formatted semantic search result chunk."""

    chunk_id: str
    document_id: str
    document_name: str
    content: str
    page_number: int | None = None
    chunk_index: int | None = None
    score: float
    metadata: dict = Field(default_factory=dict)


class SearchResponse(BaseModel):
    """Response payload for POST /api/v1/search."""

    query: str
    total_results: int
    top_k: int
    score_threshold: float | None = None
    execution_time_ms: float
    results: list[SearchResultItem]
