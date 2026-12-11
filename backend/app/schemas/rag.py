from typing import Literal
from pydantic import BaseModel, Field, field_validator

from app.core.config import settings
from app.schemas.search import SearchFilters


class ResponseConfig(BaseModel):
    """Optional configuration for retrieval and answer generation."""

    top_k: int = Field(
        default=settings.SEARCH_DEFAULT_TOP_K,
        ge=1,
        le=settings.SEARCH_MAX_TOP_K,
    )
    score_threshold: float | None = Field(
        default=settings.RAG_MIN_RELEVANCE_SCORE,
        ge=0.0,
        le=1.0,
    )
    response_style: Literal["concise", "detailed"] = "concise"
    temperature: float = Field(default=settings.LLM_TEMPERATURE, ge=0.0, le=1.0)
    max_tokens: int = Field(default=settings.LLM_MAX_OUTPUT_TOKENS, ge=64, le=4096)
    max_context_chars: int = Field(default=settings.RAG_MAX_CONTEXT_CHARS, ge=500, le=32000)


class AskRequest(BaseModel):
    """Request payload for POST /api/v1/ask."""

    question: str = Field(..., min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=100)
    filters: SearchFilters | None = None
    response_config: ResponseConfig = Field(default_factory=ResponseConfig)

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Question must not be empty or whitespace-only.")
        return stripped


class SourceCitation(BaseModel):
    """Structured source reference pointing to a retrieved chunk supplied to the LLM."""

    citation_id: int
    document_id: str
    document_name: str
    chunk_id: str
    page_number: int | None = None
    supporting_text: str
    score: float


class RetrievalInfo(BaseModel):
    """Summary of the retrieval stage for observability."""

    retrieved_count: int
    selected_count: int
    top_score: float | None = None
    retrieval_time_ms: float


class GenerationMetadata(BaseModel):
    """Summary of the LLM generation stage."""

    provider: str
    model: str
    response_style: str
    generation_time_ms: float
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class AskResponse(BaseModel):
    """Response payload for POST /api/v1/ask."""

    question: str
    answer: str
    sources: list[SourceCitation] = Field(default_factory=list)
    conversation_id: str
    grounded: bool
    insufficient_context: bool = False
    retrieval_info: RetrievalInfo
    generation_metadata: GenerationMetadata
