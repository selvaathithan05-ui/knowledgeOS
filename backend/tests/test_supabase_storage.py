from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import MagicMock, patch
import uuid

import fitz
import pytest
from fastapi import HTTPException, UploadFile

from app.database.models.document import Document
from app.services.document_service import DocumentService
from app.services.embedding.pipeline import EmbeddingPipelineService
from app.services.storage_migration import migrate_local_documents_to_supabase
from app.services.storage_service import (
    StorageError,
    StorageService,
    SupabaseStorageBackend,
    assert_object_ownership,
    build_object_path,
)


def _make_pdf_bytes(text: str = "Private Supabase Storage PDF content.") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_object_path_and_ownership_validation():
    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()
    doc_id = uuid.uuid4()

    obj_path = build_object_path(owner_a, doc_id, "report.pdf")
    assert obj_path == f"{owner_a}/{doc_id}_report.pdf"
    assert_object_ownership(obj_path, owner_a)

    with pytest.raises(StorageError, match="Access denied"):
        assert_object_ownership(obj_path, owner_b)

    with pytest.raises(StorageError, match="Invalid"):
        assert_object_ownership("../secret.pdf", owner_a)


def test_supabase_storage_backend_operations():
    backend = SupabaseStorageBackend(
        supabase_url="https://demo.supabase.co",
        service_role_key="service-role-test",
        bucket="knowledgeos-documents",
    )

    # Bucket exists and is private -> ok, upload succeeds
    mock_get_bucket = MagicMock(status_code=200)
    mock_get_bucket.json.return_value = {"id": "knowledgeos-documents", "public": False}
    mock_upload = MagicMock(status_code=200)
    mock_download = MagicMock(status_code=200, content=b"file-bytes")
    mock_sign = MagicMock(status_code=200)
    mock_sign.json.return_value = {"signedURL": "/object/sign/knowledgeos-documents/a/b.pdf?token=abc"}
    mock_delete = MagicMock(status_code=200)

    with patch("app.services.storage_service.httpx.Client") as mock_http:
        client = mock_http.return_value.__enter__.return_value
        client.get.side_effect = [mock_get_bucket, mock_download]
        client.post.side_effect = [mock_upload, mock_sign]
        client.request.return_value = mock_delete

        backend.upload_bytes("owner/doc.pdf", b"file-bytes", "application/pdf")
        assert backend.download_bytes("owner/doc.pdf") == b"file-bytes"
        signed = backend.create_signed_url("owner/doc.pdf", expires_in=60)
        assert signed.startswith("https://demo.supabase.co/storage/v1/object/sign/")
        assert backend.delete_object("owner/doc.pdf") is True

    # Reject public bucket
    mock_public_bucket = MagicMock(status_code=200)
    mock_public_bucket.json.return_value = {"id": "knowledgeos-documents", "public": True}
    with patch("app.services.storage_service.httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.get.return_value = mock_public_bucket
        with pytest.raises(StorageError, match="must be private"):
            backend.ensure_private_bucket()


def _run_coro_sync(coro):
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    raise RuntimeError("Coroutine yielded unexpectedly")


class _SyncUploadFile:
    def __init__(self, filename: str, content: bytes, content_type: str) -> None:
        self.filename = filename
        self.content_type = content_type
        self._content = content

    async def read(self) -> bytes:
        return self._content


def test_document_upload_embed_download_and_delete_with_supabase_storage(tmp_path):
    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()
    pdf_bytes = _make_pdf_bytes()

    stored_objects: dict[str, bytes] = {}
    mock_backend = MagicMock(spec=SupabaseStorageBackend)
    mock_backend.bucket = "knowledgeos-documents"
    mock_backend.upload_bytes.side_effect = lambda object_path, content, content_type="": stored_objects.__setitem__(
        object_path, content
    )
    mock_backend.download_bytes.side_effect = lambda object_path, bucket=None: stored_objects[object_path]
    mock_backend.create_signed_url.return_value = "https://demo.supabase.co/storage/v1/object/sign/test"
    mock_backend.delete_object.side_effect = lambda object_path, bucket=None: stored_objects.pop(object_path, None) is not None

    storage = StorageService(
        base_dir=str(tmp_path / "local"),
        provider="supabase",
        supabase_backend=mock_backend,
    )
    doc_service = DocumentService(storage=storage)

    mock_db = MagicMock()
    upload = _SyncUploadFile(
        filename="contract.pdf",
        content=pdf_bytes,
        content_type="application/pdf",
    )
    doc, chunks = _run_coro_sync(doc_service.ingest_document(db=mock_db, file=upload, owner_id=owner_a))

    assert doc.status == "completed"
    assert doc.storage_bucket == "knowledgeos-documents"
    assert doc.storage_path == f"{owner_a}/{doc.stored_filename}"
    assert doc.storage_path in stored_objects
    assert len(chunks) >= 1
    # Local fallback directory does not hold permanent copy when provider="supabase"
    assert not storage.get_file_path(doc.stored_filename).exists()

    # Embedding pipeline downloads from Supabase into temporary file without altering Qdrant logic
    mock_db.get.return_value = doc
    mock_provider = MagicMock()
    mock_provider.dimension = 1536
    mock_provider.embed_texts.return_value = [[0.1] * 1536]

    with (
        patch("app.services.embedding.pipeline.ensure_collection_exists"),
        patch("app.services.embedding.pipeline.upsert_document_chunks", return_value=1) as mock_upsert,
    ):
        emb_service = EmbeddingPipelineService(storage=storage, provider=mock_provider)
        embedded_doc = emb_service.embed_document(mock_db, doc.id, owner_id=owner_a)
        assert embedded_doc.embedding_status == "completed"
        assert mock_upsert.call_args.kwargs["owner_id"] == owner_a

    # Signed URL works for owner_a and is rejected for owner_b
    url = doc_service.get_download_url(mock_db, doc.id, owner_id=owner_a)
    assert url.startswith("https://")
    with pytest.raises(HTTPException) as exc_dl:
        doc_service.get_download_url(mock_db, doc.id, owner_id=owner_b)
    assert exc_dl.value.status_code == 403

    # Delete removes from Supabase Storage for owner_a (and blocks owner_b)
    with patch("app.services.document_service.delete_document_vectors", return_value=True):
        with pytest.raises(HTTPException) as exc_del:
            doc_service.delete_document(mock_db, doc.id, owner_id=owner_b)
        assert exc_del.value.status_code == 403

        doc_service.delete_document(mock_db, doc.id, owner_id=owner_a)
    assert doc.storage_path not in stored_objects


def test_non_destructive_local_to_supabase_migration(tmp_path):
    owner_a = uuid.uuid4()
    doc_id = uuid.uuid4()

    mock_backend = MagicMock(spec=SupabaseStorageBackend)
    mock_backend.bucket = "knowledgeos-documents"

    storage = StorageService(
        base_dir=str(tmp_path / "local"),
        provider="supabase",
        supabase_backend=mock_backend,
    )
    stored_name = storage.save_file(doc_id, "legacy.txt", b"Legacy local document")
    local_file = storage.get_file_path(stored_name)
    assert local_file.exists()

    doc = Document(
        id=doc_id,
        owner_id=owner_a,
        title="legacy.txt",
        original_filename="legacy.txt",
        stored_filename=stored_name,
        storage_bucket=None,
        storage_path=None,
        file_type="txt",
        file_size=21,
        source_type="file",
        status="completed",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    mock_db = MagicMock()
    mock_db.scalars.return_value.all.return_value = [doc]

    report = migrate_local_documents_to_supabase(mock_db, storage, dry_run=False)
    assert report.scanned == 1
    assert report.migrated == 1
    assert report.missing_local_files == 0
    assert doc.storage_bucket == "knowledgeos-documents"
    assert doc.storage_path == f"{owner_a}/{stored_name}"
    # Existing local file is preserved (not deleted)
    assert local_file.exists()
