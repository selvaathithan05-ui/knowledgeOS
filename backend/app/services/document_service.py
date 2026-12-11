import uuid
from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.database.models.document import Document
from app.database.models.workspace import Workspace
from app.schemas.document import DocumentChunk
from app.services.extraction.pdf_extractor import ExtractedPage, ExtractionError, extract_pdf_text
from app.services.extraction.text_extractor import extract_txt_text
from app.services.file_validator import validate_upload_file
from app.services.qdrant_service import VectorStoreError, delete_document_vectors
from app.services.storage_service import StorageError, StorageService
from app.services.text_processing.chunker import chunk_pages
from app.services.text_processing.cleaner import clean_text

logger = get_logger(__name__)


class DocumentService:
    """Coordinates document ingestion: validation, storage, extraction, cleaning, chunking, and metadata."""

    def __init__(self, storage: StorageService | None = None) -> None:
        self.storage = storage or StorageService()

    async def ingest_document(
        self,
        db: Session,
        file: UploadFile,
        workspace_id: uuid.UUID | None = None,
        owner_id: uuid.UUID | None = None,
    ) -> tuple[Document, list[DocumentChunk]]:
        """Run the full ingestion pipeline for an uploaded PDF or TXT file."""
        if workspace_id is not None and owner_id is not None:
            ws = db.get(Workspace, workspace_id)
            if not ws or ws.owner_id != owner_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to upload to this workspace.",
                )

        validated = await validate_upload_file(file)
        document_id = uuid.uuid4()
        try:
            stored_filename, storage_bucket, storage_path = self.storage.store_document(
                document_id=document_id,
                safe_filename=validated.safe_filename,
                content=validated.content,
                owner_id=owner_id,
                file_type=validated.file_type,
            )
        except StorageError as exc:
            logger.warning("Storage upload failed for document %s: %s", document_id, exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

        doc = Document(
            id=document_id,
            owner_id=owner_id,
            workspace_id=workspace_id,
            title=validated.original_filename,
            original_filename=validated.original_filename,
            stored_filename=stored_filename,
            storage_bucket=storage_bucket,
            storage_path=storage_path,
            file_type=validated.file_type,
            file_size=validated.file_size,
            source_type="file",
            status="processing",
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)

        try:
            with self.storage.open_local_copy(
                stored_filename=stored_filename,
                storage_bucket=storage_bucket,
                storage_path=storage_path,
                owner_id=owner_id,
                suffix=f".{validated.file_type}",
            ) as file_path:
                if validated.file_type == "pdf":
                    extraction = extract_pdf_text(file_path)
                else:
                    extraction = extract_txt_text(file_path)

            cleaned_pages = [
                ExtractedPage(page_number=p.page_number, text=clean_text(p.text))
                for p in extraction.pages
                if clean_text(p.text)
            ]

            if not cleaned_pages:
                raise ExtractionError("Document contains no usable text after cleaning.")

            chunks = chunk_pages(cleaned_pages, document_id=document_id)
            if not chunks:
                raise ExtractionError("Document produced no text chunks.")

            doc.status = "completed"
            doc.page_count = extraction.page_count
            doc.char_count = sum(len(p.text) for p in cleaned_pages)
            doc.chunk_count = len(chunks)
            doc.error_message = None
            db.commit()
            db.refresh(doc)
            return doc, chunks

        except ExtractionError as exc:
            doc.status = "failed"
            doc.error_message = str(exc)
            db.commit()
            db.refresh(doc)
            logger.warning("Document %s processing failed: %s", doc.id, exc)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        except Exception as exc:
            doc.status = "failed"
            doc.error_message = "Unexpected error during document processing."
            db.commit()
            db.refresh(doc)
            logger.exception("Unexpected error processing document %s", doc.id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to process document.",
            ) from exc

    def list_documents(self, db: Session, owner_id: uuid.UUID | None = None) -> list[Document]:
        """Return documents owned by owner_id (or all if owner_id is None), ordered by creation time descending."""
        stmt = select(Document)
        if owner_id is not None:
            stmt = stmt.where(Document.owner_id == owner_id)
        stmt = stmt.order_by(Document.created_at.desc())
        return list(db.scalars(stmt).all())

    def get_document(
        self,
        db: Session,
        document_id: uuid.UUID,
        owner_id: uuid.UUID | None = None,
    ) -> Document:
        """Retrieve a single document by ID, enforcing ownership when owner_id is given."""
        doc = db.get(Document, document_id)
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found.",
            )
        if owner_id is not None and doc.owner_id != owner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this document.",
            )
        return doc

    def get_download_url(
        self,
        db: Session,
        document_id: uuid.UUID,
        owner_id: uuid.UUID | None = None,
        expires_in: int = 60,
    ) -> str:
        """Return a short-lived signed download URL for an owner-verified document."""
        doc = self.get_document(db, document_id, owner_id=owner_id)
        try:
            return self.storage.create_download_url(
                storage_bucket=doc.storage_bucket,
                storage_path=doc.storage_path,
                owner_id=doc.owner_id,
                expires_in=expires_in,
            )
        except StorageError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    @staticmethod
    def _end_open_transaction(db: Session) -> None:
        in_tx = getattr(db, "in_transaction", None)
        if callable(in_tx) and in_tx() is True:
            db.rollback()

    def delete_document(
        self,
        db: Session,
        document_id: uuid.UUID,
        owner_id: uuid.UUID | None = None,
    ) -> None:
        """Delete document vectors first, then stored file, then PostgreSQL metadata.

        PostgreSQL, Qdrant, and Supabase Storage do not share a distributed transaction:
        - If Qdrant deletion fails, PostgreSQL and Storage remain untouched (HTTP 503).
        - If Storage deletion fails, PostgreSQL record is preserved so deletion can be retried (HTTP 503).
        - Already-absent vectors or Storage objects are treated safely as cleaned up.
        - If PostgreSQL commit fails after external cleanup, rollback is guarded and HTTP 500
          preserves the record and instructs safe idempotent retry.
        """
        doc = self.get_document(db, document_id, owner_id=owner_id)
        stored_filename = doc.stored_filename
        storage_bucket = doc.storage_bucket
        storage_path = doc.storage_path
        doc_owner_id = doc.owner_id
        self._end_open_transaction(db)

        try:
            vectors_deleted = delete_document_vectors(
                document_id=document_id,
                owner_id=doc_owner_id,
            )
        except VectorStoreError as exc:
            logger.error(
                "Aborting document %s deletion because vector deletion failed: %s",
                document_id,
                exc,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Failed to delete document vectors from vector store; database record was preserved. Please retry.",
            ) from exc

        if not vectors_deleted:
            logger.error(
                "Aborting document %s deletion because vector deletion returned False.",
                document_id,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Failed to delete document vectors from vector store; database record was preserved. Please retry.",
            )

        try:
            self.storage.delete_document_file(
                stored_filename=stored_filename,
                storage_bucket=storage_bucket,
                storage_path=storage_path,
                owner_id=doc_owner_id,
            )
        except (StorageError, ValueError, Exception) as exc:
            logger.error(
                "Vectors removed for document %s, but storage cleanup failed (%s). Record preserved for retry.",
                document_id,
                exc.__class__.__name__,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Document vectors were removed, but deleting the stored file failed; "
                    "database record was preserved. Please retry deletion."
                ),
            ) from exc

        doc = self.get_document(db, document_id, owner_id=owner_id)
        try:
            db.delete(doc)
            db.commit()
        except Exception as exc:
            rollback_error: Exception | None = None
            try:
                db.rollback()
            except Exception as rb_exc:
                rollback_error = rb_exc
                logger.error(
                    "PostgreSQL rollback also failed for document %s after commit error (%s): %s",
                    document_id,
                    exc.__class__.__name__,
                    rb_exc.__class__.__name__,
                )
            logger.error(
                "External cleanup succeeded for document %s, but PostgreSQL commit failed (%s). Record preserved for retry.",
                document_id,
                exc.__class__.__name__,
            )
            detail = (
                "Document vectors and stored file were removed, but deleting the database record failed. "
                "The document record was preserved; retry deletion to complete cleanup."
            )
            if rollback_error is not None:
                detail += " Database rollback also encountered an error."
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=detail,
            ) from exc
