from datetime import datetime, timezone
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.rag import ResponseConfig, SourceCitation
from app.schemas.search import SearchFilters


class ConversationTurn(BaseModel):
    """A single user or assistant turn supplied to prompt construction."""

    role: Literal["user", "assistant"]
    content: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ConversationSession(BaseModel):
    """Ephemeral session container used only when no database session is supplied."""

    conversation_id: str
    owner_id: uuid.UUID | None = None
    turns: list[ConversationTurn] = Field(default_factory=list)


class ConversationCreateRequest(BaseModel):
    """Request payload for creating a persistent conversation."""

    title: str | None = Field(default=None, max_length=255)
    workspace_id: uuid.UUID | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank_if_provided(cls, v: str | None) -> str | None:
        if v is None:
            return None
        stripped = v.strip()
        if not stripped:
            raise ValueError("Conversation title must not be empty or whitespace-only.")
        return stripped


class ConversationUpdateRequest(BaseModel):
    """Request payload for updating conversation metadata."""

    title: str | None = Field(default=None, max_length=255)
    workspace_id: uuid.UUID | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank_if_provided(cls, v: str | None) -> str | None:
        if v is None:
            return None
        stripped = v.strip()
        if not stripped:
            raise ValueError("Conversation title must not be empty or whitespace-only.")
        return stripped


class ConversationMessageRequest(BaseModel):
    """Request payload for continuing an existing conversation."""

    question: str = Field(..., min_length=1, max_length=2000)
    filters: SearchFilters | None = None
    response_config: ResponseConfig = Field(default_factory=ResponseConfig)

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Question must not be empty or whitespace-only.")
        return stripped


class MessageResponse(BaseModel):
    """Serialized conversation message including grounded source citations."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    citations: list[SourceCitation] = Field(default_factory=list)
    retrieval_metadata: dict | None = None
    created_at: datetime


class ConversationResponse(BaseModel):
    """Serialized conversation summary metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    workspace_id: uuid.UUID | None = None
    title: str
    message_count: int = 0
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """Paginated list of user-owned conversations."""

    items: list[ConversationResponse]
    total: int
    limit: int
    offset: int


class ConversationDetailResponse(BaseModel):
    """Conversation metadata paired with paginated chronological messages."""

    conversation: ConversationResponse
    messages: list[MessageResponse]
    total_messages: int
    limit: int
    offset: int


class MessageListResponse(BaseModel):
    """Paginated chronological messages for a single conversation."""

    items: list[MessageResponse]
    total: int
    limit: int
    offset: int


class ConversationDeleteResponse(BaseModel):
    """Confirmation payload returned after deleting a conversation."""

    deleted: bool = True
    conversation_id: uuid.UUID
