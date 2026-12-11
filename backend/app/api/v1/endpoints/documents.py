import uuid
from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.rate_limiter import rate_limit_ai
from app.database.models.user import User
from app.database.session import get_db
from app.schemas.document import (
    DocumentDeleteResponse,
    DocumentDownloadResponse,
    DocumentListResponse,
    DocumentResponse,
    DocumentUploadResponse,
)
from app.services.document_service import DocumentService
from app.services.embedding.pipeline import EmbeddingPipelineService

router = APIRouter(prefix="/documents", tags=["Documents"])


def get_document_service() -> DocumentService:
    return DocumentService()


def get_embedding_pipeline_service() -> EmbeddingPipelineService:
    return EmbeddingPipelineService()


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_ai)],
    summary="Upload and process a PDF or TXT document",
)
async def upload_document(
    file: UploadFile = File(...),
    workspace_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    doc, chunks = await service.ingest_document(
        db=db,
        file=file,
        workspace_id=workspace_id,
        owner_id=current_user.id,
    )
    return DocumentUploadResponse(
        document=DocumentResponse.model_validate(doc),
        chunks_preview=chunks[:5],
    )


@router.get(
    "",
    response_model=DocumentListResponse,
    summary="List uploaded documents",
)
def list_documents(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    docs = service.list_documents(db, owner_id=current_user.id)
    return DocumentListResponse(
        items=[DocumentResponse.model_validate(d) for d in docs],
        total=len(docs),
    )


@router.get(
    "/{document_id}",
    response_model=DocumentResponse,
    summary="Get document metadata",
)
def get_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    doc = service.get_document(db, document_id, owner_id=current_user.id)
    return DocumentResponse.model_validate(doc)


@router.delete(
    "/{document_id}",
    response_model=DocumentDeleteResponse,
    summary="Delete a document and its stored file",
)
def delete_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    service.delete_document(db, document_id, owner_id=current_user.id)
    return DocumentDeleteResponse(
        id=document_id,
        deleted=True,
        message="Document and associated file deleted.",
    )


@router.post(
    "/{document_id}/embed",
    response_model=DocumentResponse,
    dependencies=[Depends(rate_limit_ai)],
    summary="Generate embeddings for a processed document and store them in Qdrant",
)
def embed_document(
    document_id: uuid.UUID,
    force: bool = Query(default=False, description="Force re-embedding even if already completed."),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    pipeline: EmbeddingPipelineService = Depends(get_embedding_pipeline_service),
):
    doc = pipeline.embed_document(
        db=db,
        document_id=document_id,
        force=force,
        owner_id=current_user.id,
    )
    return DocumentResponse.model_validate(doc)


@router.get(
    "/{document_id}/download-url",
    response_model=DocumentDownloadResponse,
    summary="Generate a short-lived signed download URL for an owned document",
)
def get_document_download_url(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    expires_in = 60
    url = service.get_download_url(
        db=db,
        document_id=document_id,
        owner_id=current_user.id,
        expires_in=expires_in,
    )
    return DocumentDownloadResponse(
        document_id=document_id,
        download_url=url,
        expires_in_seconds=expires_in,
    )
