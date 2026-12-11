import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import fitz
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.endpoints.documents import get_document_service
from app.core.config import settings
from app.database.models.document import Document
from app.database.models.user import User
from app.database.session import get_db
from app.main import app
from app.services.document_service import DocumentService
from app.services.storage_service import StorageService


class InMemoryDB:
    """Minimal in-memory session stub for testing Document CRUD without a live PostgreSQL server."""

    def __init__(self) -> None:
        self.store: dict[uuid.UUID, Document] = {}

    def add(self, obj: Document) -> None:
        now = datetime.now(timezone.utc)
        if not obj.created_at:
            obj.created_at = now
        if not obj.updated_at:
            obj.updated_at = now
        if obj.page_count is None:
            obj.page_count = 0
        if obj.char_count is None:
            obj.char_count = 0
        if obj.chunk_count is None:
            obj.chunk_count = 0
        if obj.embedding_status is None:
            obj.embedding_status = "pending"
        if obj.embedded_chunk_count is None:
            obj.embedded_chunk_count = 0
        self.store[obj.id] = obj

    def commit(self) -> None:
        for obj in self.store.values():
            obj.updated_at = datetime.now(timezone.utc)

    def refresh(self, obj: Document) -> None:
        pass

    def get(self, model, doc_id: uuid.UUID):
        return self.store.get(doc_id)

    def scalars(self, stmt):
        result = MagicMock()
        result.all.return_value = list(self.store.values())
        return result

    def delete(self, obj: Document) -> None:
        self.store.pop(obj.id, None)


@pytest.fixture
def client_and_storage(tmp_path):
    db = InMemoryDB()
    storage = StorageService(base_dir=str(tmp_path / "storage"))
    service = DocumentService(storage=storage)
    test_user = User(
        id=uuid.uuid4(),
        full_name="Upload Test User",
        email="upload.test@example.com",
        hashed_password=None,
        is_active=True,
    )

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_document_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: test_user

    try:
        with (
            patch("app.services.document_service.delete_document_vectors"),
            TestClient(app) as client,
        ):
            yield client, storage, db
    finally:
        app.dependency_overrides.clear()


def _make_pdf_bytes(text: str = "KnowledgeOS test PDF content.") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_upload_pdf_and_retrieve_and_delete(client_and_storage):
    client, storage, _ = client_and_storage
    pdf_bytes = _make_pdf_bytes()

    res = client.post(
        "/api/v1/documents/upload",
        files={"file": ("report.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 201
    body = res.json()
    doc = body["document"]
    assert doc["original_filename"] == "report.pdf"
    assert doc["file_type"] == "pdf"
    assert doc["status"] == "completed"
    assert doc["page_count"] == 1
    assert doc["chunk_count"] >= 1
    assert len(body["chunks_preview"]) >= 1
    assert storage.get_file_path(doc["stored_filename"]).exists()

    # List
    list_res = client.get("/api/v1/documents")
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1

    # Get
    get_res = client.get(f"/api/v1/documents/{doc['id']}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == doc["id"]

    # Delete
    del_res = client.delete(f"/api/v1/documents/{doc['id']}")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True
    assert not storage.get_file_path(doc["stored_filename"]).exists()


def test_upload_txt_success(client_and_storage):
    client, _, _ = client_and_storage
    res = client.post(
        "/api/v1/documents/upload",
        files={"file": ("notes.txt", b"First paragraph.\n\nSecond paragraph.", "text/plain")},
    )
    assert res.status_code == 201
    doc = res.json()["document"]
    assert doc["file_type"] == "txt"
    assert doc["status"] == "completed"
    assert doc["chunk_count"] == 1


def test_reject_invalid_extension_and_empty_file(client_and_storage):
    client, _, _ = client_and_storage

    bad_ext = client.post(
        "/api/v1/documents/upload",
        files={"file": ("script.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    empty_file = client.post(
        "/api/v1/documents/upload",
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert empty_file.status_code == 400


def test_reject_oversized_file(client_and_storage, monkeypatch):
    client, _, _ = client_and_storage
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_BYTES", 10)

    res = client.post(
        "/api/v1/documents/upload",
        files={"file": ("big.txt", b"0123456789ABCDEF", "text/plain")},
    )
    assert res.status_code == 413


def test_processing_failure_marks_document_failed(client_and_storage):
    client, _, db = client_and_storage
    # Valid PDF header, corrupted body
    res = client.post(
        "/api/v1/documents/upload",
        files={"file": ("broken.pdf", b"%PDF-1.4\nbroken", "application/pdf")},
    )
    assert res.status_code == 422
    assert len(db.store) == 1
    failed_doc = next(iter(db.store.values()))
    assert failed_doc.status == "failed"
    assert failed_doc.error_message is not None


def test_upload_requires_authentication():
    app.dependency_overrides.clear()
    with TestClient(app) as client:
        res = client.post(
            "/api/v1/documents/upload",
            files={"file": ("notes.txt", b"Hello", "text/plain")},
        )
    assert res.status_code == 401


def test_upload_exact_size_limit_and_misleading_mime_and_signature(client_and_storage, monkeypatch):
    from app.core import config as cfg_mod

    client, _, _ = client_and_storage
    monkeypatch.setattr(cfg_mod.settings, "MAX_UPLOAD_SIZE_BYTES", 32)

    # Exactly at limit (32 bytes) succeeds
    exact = b"A" * 32
    res_exact = client.post(
        "/api/v1/documents/upload",
        files={"file": ("exact.txt", exact, "text/plain")},
    )
    assert res_exact.status_code == 201

    # Misleading MIME type (.pdf labeled as text/plain) -> 400
    res_mime = client.post(
        "/api/v1/documents/upload",
        files={"file": ("fake.pdf", b"%PDF-1.4\nhello", "text/plain")},
    )
    assert res_mime.status_code == 400

    # Invalid PDF signature -> 400
    res_sig = client.post(
        "/api/v1/documents/upload",
        files={"file": ("bad.pdf", b"NOT_A_PDF_BODY", "application/pdf")},
    )
    assert res_sig.status_code == 400


def test_bounded_upload_stops_reading_early_and_closes_stream(monkeypatch):
    import asyncio
    from app.core import config as cfg_mod
    from app.services.file_validator import validate_upload_file

    monkeypatch.setattr(cfg_mod.settings, "MAX_UPLOAD_SIZE_BYTES", 100)

    class _CountingStreamUpload:
        def __init__(self, total_bytes: int, chunk_size: int = 30) -> None:
            self.filename = "huge.txt"
            self.content_type = "text/plain"
            self.remaining = total_bytes
            self.read_calls = 0
            self.closed = False
            self._chunk_size = chunk_size

        async def read(self, size: int = -1) -> bytes:
            self.read_calls += 1
            if self.remaining <= 0:
                return b""
            n = self._chunk_size if size < 0 else min(size, self.remaining)
            self.remaining -= n
            return b"X" * n

        async def close(self) -> None:
            self.closed = True

    stream = _CountingStreamUpload(total_bytes=10_000_000)
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(validate_upload_file(stream))  # type: ignore[arg-type]

    assert exc_info.value.status_code == 413
    # Stopped reading at 101 bytes (read_calls == 1), NOT after buffering 10 MB
    assert stream.read_calls == 1
    assert stream.remaining == 10_000_000 - 101
    assert stream.closed is True
