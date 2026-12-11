import uuid
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.database.models.document import Document
from app.schemas.document import DocumentChunk
from app.services.embedding.provider import EmbeddingError, EmbeddingProvider, get_embedding_provider
from app.services.extraction.pdf_extractor import ExtractedPage, extract_pdf_text
from app.services.extraction.text_extractor import extract_txt_text
from app.services.qdrant_service import (
    VectorStoreError,
    delete_document_point_ids,
    delete_document_vectors,
    ensure_collection_exists,
    prune_obsolete_document_vectors,
    restore_document_vectors,
    snapshot_document_vectors,
    upsert_document_chunks,
)
from app.services.storage_service import StorageService
from app.services.text_processing.chunker import chunk_pages
from app.services.text_processing.cleaner import clean_text

logger = get_logger(__name__)


class EmbeddingPipelineService:
    """Generates embeddings for a processed document and stores them in Qdrant."""

    def __init__(
        self,
        storage: StorageService | None = None,
        provider: EmbeddingProvider | None = None,
        qdrant_client=None,
    ) -> None:
        self.storage = storage or StorageService()
        self._provider = provider
        self._qdrant_client = qdrant_client

    def _get_provider(self) -> EmbeddingProvider:
        return self._provider or get_embedding_provider()

    @staticmethod
    def _end_open_transaction(db: Session) -> None:
        in_tx = getattr(db, "in_transaction", None)
        if callable(in_tx) and in_tx() is True:
            db.rollback()

    def embed_document(
        self,
        db: Session,
        document_id: uuid.UUID,
        force: bool = False,
        owner_id: uuid.UUID | None = None,
    ) -> Document:
        """Extract, clean, chunk, embed, and safely upsert a document's chunks into Qdrant."""
        doc = db.get(Document, document_id)
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found.",
            )
        if owner_id is not None and doc.owner_id != owner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to embed this document.",
            )

        if doc.status != "completed":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Document must complete ingestion before embedding.",
            )

        if doc.embedding_status == "completed" and not force:
            logger.info("Document %s already embedded; skipping duplicate processing.", doc.id)
            return doc

        prior_status = doc.embedding_status
        prior_embedded_count = int(doc.embedded_chunk_count or 0)
        may_have_existing_vectors = prior_status == "completed" or (
            prior_status == "failed" and prior_embedded_count > 0
        )

        doc_id = doc.id
        doc_owner_id = doc.owner_id
        doc_workspace_id = doc.workspace_id
        doc_original_filename = doc.original_filename
        doc_stored_filename = doc.stored_filename
        doc_storage_bucket = doc.storage_bucket
        doc_storage_path = doc.storage_path
        doc_file_type = doc.file_type

        doc.embedding_status = "processing"
        doc.embedding_error = None
        db.commit()
        # End any implicit read transaction before external Storage, Gemini, and Qdrant network calls.
        self._end_open_transaction(db)

        inserted_point_ids: list[str] = []
        prior_points: list = []
        snapshot_taken = False
        qdrant_mutation_started = False
        client_kwargs = {"client": self._qdrant_client} if self._qdrant_client is not None else {}

        try:
            with self.storage.open_local_copy(
                stored_filename=doc_stored_filename,
                storage_bucket=doc_storage_bucket,
                storage_path=doc_storage_path,
                owner_id=doc_owner_id,
                suffix=f".{doc_file_type}",
            ) as file_path:
                extraction = (
                    extract_pdf_text(file_path)
                    if doc_file_type == "pdf"
                    else extract_txt_text(file_path)
                )
            cleaned_pages = [
                ExtractedPage(page_number=p.page_number, text=clean_text(p.text))
                for p in extraction.pages
                if clean_text(p.text)
            ]
            chunks = chunk_pages(cleaned_pages, document_id=doc_id)
            if not chunks:
                raise EmbeddingError("No chunks available for embedding.")

            # Generate and validate ALL embedding batches BEFORE touching Qdrant so provider
            # failures never leave half-indexed or overwritten vectors.
            provider = self._get_provider()
            batch_size = settings.EMBEDDING_BATCH_SIZE
            all_batches: list[tuple[list[DocumentChunk], list[list[float]]]] = []
            for i in range(0, len(chunks), batch_size):
                batch = chunks[i : i + batch_size]
                vectors = provider.embed_texts(
                    [c.content for c in batch],
                    task_type="RETRIEVAL_DOCUMENT",
                )
                all_batches.append((batch, vectors))

            ensure_collection_exists(vector_size=provider.dimension, **client_kwargs)

            if may_have_existing_vectors:
                prior_points = snapshot_document_vectors(
                    document_id=doc_id,
                    owner_id=doc_owner_id,
                    **client_kwargs,
                )
                snapshot_taken = True

            total_upserted = 0
            for batch, vectors in all_batches:
                upserted = upsert_document_chunks(
                    document_id=doc_id,
                    original_filename=doc_original_filename,
                    chunks=batch,
                    vectors=vectors,
                    owner_id=doc_owner_id,
                    workspace_id=doc_workspace_id,
                    file_type=doc_file_type,
                    **client_kwargs,
                )
                qdrant_mutation_started = True
                total_upserted += upserted
                inserted_point_ids.extend(c.chunk_id for c in batch)

            # Prune obsolete points on force re-embedding OR retries after a failed attempt
            # so orphans from prior partial cleanup failures are reconciled even when force=False.
            if force or prior_status in ("completed", "failed"):
                prune_obsolete_document_vectors(
                    document_id=doc_id,
                    keep_point_ids=inserted_point_ids,
                    owner_id=doc_owner_id,
                    **client_kwargs,
                )

            refetched = db.get(Document, doc_id)
            if not refetched:
                try:
                    delete_document_vectors(
                        document_id=doc_id,
                        owner_id=doc_owner_id,
                        **client_kwargs,
                    )
                except VectorStoreError:
                    pass
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Document was deleted while embedding was in progress; newly inserted vectors were cleaned up.",
                )

            refetched.embedding_status = "completed"
            refetched.embedded_chunk_count = total_upserted
            refetched.embedding_error = None
            db.commit()
            return refetched

        except HTTPException:
            raise
        except (EmbeddingError, VectorStoreError, Exception) as exc:
            base_error = (
                str(exc)
                if isinstance(exc, (EmbeddingError, VectorStoreError))
                else "Unexpected error during embedding generation."
            )
            if not isinstance(exc, (EmbeddingError, VectorStoreError)):
                logger.exception("Unexpected embedding error for document %s", doc_id)

            error_msg, recovered_count = self._recover_failed_embedding(
                doc_id=doc_id,
                owner_id=doc_owner_id,
                inserted_point_ids=inserted_point_ids,
                prior_points=prior_points,
                snapshot_taken=snapshot_taken,
                may_have_existing_vectors=may_have_existing_vectors,
                prior_embedded_count=prior_embedded_count,
                qdrant_mutation_started=qdrant_mutation_started,
                base_error=base_error,
                qdrant_client=self._qdrant_client,
            )

            refetched = db.get(Document, doc_id)
            if refetched is not None:
                refetched.embedding_status = "failed"
                refetched.embedded_chunk_count = recovered_count
                refetched.embedding_error = error_msg
                db.commit()

            logger.warning("Embedding failed for document %s: %s", doc_id, error_msg)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=error_msg,
            ) from exc

    @staticmethod
    def _recover_failed_embedding(
        doc_id: uuid.UUID,
        owner_id: uuid.UUID | None,
        inserted_point_ids: list[str],
        prior_points: list,
        snapshot_taken: bool,
        may_have_existing_vectors: bool,
        prior_embedded_count: int,
        qdrant_mutation_started: bool,
        base_error: str,
        qdrant_client=None,
    ) -> tuple[str, int]:
        """Preserve or restore prior indexed vectors when present, else clean up only attempt points."""
        if not qdrant_mutation_started or not inserted_point_ids:
            # No Qdrant upserts succeeded in this attempt; pre-existing vectors (if any) were untouched.
            if snapshot_taken:
                return base_error, len(prior_points)
            if may_have_existing_vectors:
                return base_error, prior_embedded_count
            return base_error, 0

        client_kwargs = {"client": qdrant_client} if qdrant_client is not None else {}

        if prior_points:
            prior_map = {str(p.id): p for p in prior_points}
            new_only_ids = [pid for pid in inserted_point_ids if pid not in prior_map]
            overwritten_points = [
                prior_map[pid] for pid in dict.fromkeys(inserted_point_ids) if pid in prior_map
            ]
            try:
                if new_only_ids:
                    delete_document_point_ids(
                        document_id=doc_id,
                        point_ids=new_only_ids,
                        owner_id=owner_id,
                        **client_kwargs,
                    )
                if overwritten_points:
                    restore_document_vectors(
                        points=overwritten_points,
                        batch_size=settings.EMBEDDING_BATCH_SIZE,
                        **client_kwargs,
                    )
                return (
                    f"{base_error} Previous {len(prior_points)} indexed vector(s) were preserved/restored; retry force embedding to update.",
                    len(prior_points),
                )
            except (VectorStoreError, Exception) as restore_exc:
                logger.error(
                    "Failed to restore prior vectors for document %s: %s",
                    doc_id,
                    restore_exc,
                )
                return (
                    f"{base_error} Restoring previous indexed vectors also failed ({restore_exc}); retry force embedding or delete document to recover.",
                    0,
                )

        try:
            delete_document_point_ids(
                document_id=doc_id,
                point_ids=inserted_point_ids,
                owner_id=owner_id,
                **client_kwargs,
            )
            return base_error, 0
        except (VectorStoreError, Exception) as cleanup_exc:
            logger.error(
                "Partial vector cleanup failed for document %s (%d points): %s",
                doc_id,
                len(inserted_point_ids),
                cleanup_exc,
            )
            return (
                f"{base_error} Partial vector cleanup also failed ({cleanup_exc}); "
                "re-run embedding or delete document to recover.",
                0,
            )
