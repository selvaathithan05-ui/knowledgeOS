import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict


class DocumentChunk(BaseModel):
    """Represents a single text chunk with ordering and optional page reference."""

    chunk_id: str
    chunk_index: int
    content: str
    page_number: int | None = None
    char_count: int


class DocumentResponse(BaseModel):
    """Public document metadata returned by API endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID | None = None
    title: str
    original_filename: str
    stored_filename: str
    file_type: str
    file_size: int
    source_type: str
    status: str
    page_count: int
    char_count: int
    chunk_count: int
    error_message: str | None = None
    embedding_status: str = "pending"
    embedded_chunk_count: int = 0
    embedding_error: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentUploadResponse(BaseModel):
    """Response returned after uploading and processing a document."""

    document: DocumentResponse
    chunks_preview: list[DocumentChunk] = []


class DocumentListResponse(BaseModel):
    """Paginated or full list of documents."""

    items: list[DocumentResponse]
    total: int


class DocumentDeleteResponse(BaseModel):
    """Confirmation of document deletion."""

    id: uuid.UUID
    deleted: bool
    message: str


class DocumentDownloadResponse(BaseModel):
    """Short-lived signed download URL for an authorized document owner."""

    document_id: uuid.UUID
    download_url: str
    expires_in_seconds: int
