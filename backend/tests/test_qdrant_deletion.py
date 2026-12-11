from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
import uuid

import httpx
import pytest
from fastapi import HTTPException
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import FilterSelector
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.base import Base
from app.database.models.document import Document
from app.database.models.user import User
from app.services.document_service import DocumentService
from app.services.qdrant_service import VectorStoreError, delete_document_vectors
from app.services.storage_service import StorageError, StorageService


def _make_doc(doc_id: uuid.UUID, owner_id: uuid.UUID, stored_name: str) -> Document:
    return Document(
        id=doc_id,
        owner_id=owner_id,
        title="sample.txt",
        original_filename="sample.txt",
        stored_filename=stored_name,
        file_type="txt",
        file_size=5,
        source_type="file",
        status="completed",
    )


def test_delete_document_vectors_filters_by_document_and_owner():
    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()
    doc_a = uuid.uuid4()
    doc_b = uuid.uuid4()

    points = [
        {"id": "p1", "document_id": str(doc_a), "owner_id": str(owner_a)},
        {"id": "p2", "document_id": str(doc_b), "owner_id": str(owner_a)},
        {"id": "p3", "document_id": str(doc_a), "owner_id": str(owner_b)},
    ]

    def fake_delete(collection_name, points_selector):
        assert isinstance(points_selector, FilterSelector)
        conds = {c.key: c.match.value for c in points_selector.filter.must}
        points[:] = [
            p
            for p in points
            if not all(p.get(k) == v for k, v in conds.items())
        ]

    mock_qdrant = MagicMock()
    mock_qdrant.delete.side_effect = fake_delete

    assert delete_document_vectors(doc_a, owner_id=owner_a, collection_name="knowledgeos_chunks", client=mock_qdrant) is True
    assert [p["id"] for p in points] == ["p2", "p3"]

    # Repeated deletion on already-empty vector set is safe and idempotent
    assert delete_document_vectors(doc_a, owner_id=owner_a, collection_name="knowledgeos_chunks", client=mock_qdrant) is True
    assert [p["id"] for p in points] == ["p2", "p3"]


def test_delete_document_vectors_missing_collection_vs_unexpected_404_and_timeout():
    doc_id = uuid.uuid4()
    owner_id = uuid.uuid4()

    # 1. Confirmed missing target collection JSON 404 -> True
    mock_qdrant_col_404 = MagicMock()
    mock_qdrant_col_404.delete.side_effect = UnexpectedResponse(
        status_code=404,
        reason_phrase="Not Found",
        content=b'{"status":{"error":"Not found: Collection `knowledgeos_chunks` doesn\'t exist!"},"time":0.0}',
        headers=httpx.Headers(),
    )
    assert delete_document_vectors(doc_id, owner_id=owner_id, collection_name="knowledgeos_chunks", client=mock_qdrant_col_404) is True

    # 2. Different collection missing -> VectorStoreError (not treated as clean absence)
    mock_qdrant_other_404 = MagicMock()
    mock_qdrant_other_404.delete.side_effect = UnexpectedResponse(
        status_code=404,
        reason_phrase="Not Found",
        content=b'{"status":{"error":"Not found: Collection `unrelated_collection` doesn\'t exist!"},"time":0.0}',
        headers=httpx.Headers(),
    )
    with pytest.raises(VectorStoreError, match="HTTP 404"):
        delete_document_vectors(doc_id, owner_id=owner_id, collection_name="knowledgeos_chunks", client=mock_qdrant_other_404)

    # 3. Generic 404 without collection identifier (proxy/wrong path) -> VectorStoreError
    mock_qdrant_proxy_404 = MagicMock()
    mock_qdrant_proxy_404.delete.side_effect = UnexpectedResponse(
        status_code=404,
        reason_phrase="Not Found",
        content=b"<html>404 Page Not Found</html>",
        headers=httpx.Headers(),
    )
    with pytest.raises(VectorStoreError, match="HTTP 404"):
        delete_document_vectors(doc_id, owner_id=owner_id, collection_name="knowledgeos_chunks", client=mock_qdrant_proxy_404)

    # 4. Non-404 provider failure & timeout -> VectorStoreError
    mock_qdrant_500 = MagicMock()
    mock_qdrant_500.delete.side_effect = UnexpectedResponse(
        status_code=500,
        reason_phrase="Internal Server Error",
        content=b"Upstream error",
        headers=httpx.Headers(),
    )
    with pytest.raises(VectorStoreError, match="HTTP 500"):
        delete_document_vectors(doc_id, owner_id=owner_id, collection_name="knowledgeos_chunks", client=mock_qdrant_500)

    mock_qdrant_timeout = MagicMock()
    mock_qdrant_timeout.delete.side_effect = httpx.ReadTimeout("Qdrant timed out")
    with pytest.raises(VectorStoreError, match="ReadTimeout"):
        delete_document_vectors(doc_id, owner_id=owner_id, collection_name="knowledgeos_chunks", client=mock_qdrant_timeout)


def test_safe_delete_success_order_qdrant_then_storage_then_db(tmp_path):
    owner_a = uuid.uuid4()
    doc_id = uuid.uuid4()
    storage = StorageService(base_dir=str(tmp_path / "storage"))
    stored_name = storage.save_file(doc_id, "sample.txt", b"hello")
    doc = _make_doc(doc_id, owner_a, stored_name)

    call_order: list[str] = []
    mock_db = MagicMock()
    mock_db.get.return_value = doc
    mock_db.delete.side_effect = lambda _: call_order.append("db_delete")
    mock_db.commit.side_effect = lambda: call_order.append("db_commit")

    mock_qdrant = MagicMock()
    mock_qdrant.delete.side_effect = lambda **_: call_order.append("qdrant_delete")

    orig_del_file = storage.delete_document_file

    def tracked_storage_del(**kwargs):
        call_order.append("storage_delete")
        return orig_del_file(**kwargs)

    with (
        patch("app.services.qdrant_service.get_qdrant_client", return_value=mock_qdrant),
        patch.object(storage, "delete_document_file", side_effect=tracked_storage_del),
    ):
        doc_svc = DocumentService(storage=storage)
        doc_svc.delete_document(mock_db, doc_id, owner_id=owner_a)

    assert call_order == ["qdrant_delete", "storage_delete", "db_delete", "db_commit"]
    assert not storage.get_file_path(stored_name).exists()


def test_qdrant_or_storage_failure_preserves_postgres_and_allows_retry(tmp_path):
    owner_a = uuid.uuid4()
    doc_id = uuid.uuid4()
    storage = StorageService(base_dir=str(tmp_path / "storage"))
    stored_name = storage.save_file(doc_id, "sample.txt", b"hello")
    doc = _make_doc(doc_id, owner_a, stored_name)

    mock_db = MagicMock()
    mock_db.get.return_value = doc

    # Case 1: Qdrant exception -> HTTP 503, DB & storage untouched
    mock_qdrant = MagicMock()
    mock_qdrant.delete.side_effect = RuntimeError("Qdrant temporary outage")
    with patch("app.services.qdrant_service.get_qdrant_client", return_value=mock_qdrant):
        doc_svc = DocumentService(storage=storage)
        with pytest.raises(HTTPException) as exc_info:
            doc_svc.delete_document(mock_db, doc_id, owner_id=owner_a)
        assert exc_info.value.status_code == 503
    mock_db.delete.assert_not_called()
    assert storage.get_file_path(stored_name).exists()

    # Case 2: Storage cleanup failure -> HTTP 503, DB record preserved for retry
    with (
        patch("app.services.document_service.delete_document_vectors", return_value=True),
        patch.object(storage, "delete_document_file", side_effect=StorageError("Storage 503")),
    ):
        doc_svc = DocumentService(storage=storage)
        with pytest.raises(HTTPException) as exc_storage:
            doc_svc.delete_document(mock_db, doc_id, owner_id=owner_a)
        assert exc_storage.value.status_code == 503
        assert "stored file failed" in exc_storage.value.detail.lower()
    mock_db.delete.assert_not_called()
    mock_db.commit.assert_not_called()
    assert storage.get_file_path(stored_name).exists()

    # Case 3: Retry succeeds cleanly once Storage recovers (and even if object already absent)
    with patch("app.services.document_service.delete_document_vectors", return_value=True):
        doc_svc = DocumentService(storage=storage)
        doc_svc.delete_document(mock_db, doc_id, owner_id=owner_a)
    mock_db.delete.assert_called_once_with(doc)
    mock_db.commit.assert_called_once()
    assert not storage.get_file_path(stored_name).exists()


def test_already_absent_storage_object_and_rollback_error_guard(tmp_path):
    owner_a = uuid.uuid4()
    doc_id = uuid.uuid4()
    storage = StorageService(base_dir=str(tmp_path / "storage"))
    # File intentionally absent from disk/storage
    doc = _make_doc(doc_id, owner_a, f"{doc_id}_missing.txt")

    mock_db = MagicMock()
    mock_db.get.return_value = doc
    mock_db.commit.side_effect = [RuntimeError("PG connection drop"), RuntimeError("PG connection drop 2"), None]

    # Commit failure with clean rollback -> HTTP 500 with recovery message
    with patch("app.services.document_service.delete_document_vectors", return_value=True):
        doc_svc = DocumentService(storage=storage)
        with pytest.raises(HTTPException) as exc_info:
            doc_svc.delete_document(mock_db, doc_id, owner_id=owner_a)
        assert exc_info.value.status_code == 500
        assert "vectors and stored file were removed" in exc_info.value.detail.lower()
        assert "retry" in exc_info.value.detail.lower()
        mock_db.rollback.assert_called_once()

    # Commit failure + rollback ALSO fails -> rollback error does NOT mask HTTP 500 recovery detail
    mock_db.rollback.side_effect = RuntimeError("Rollback socket closed")
    with patch("app.services.document_service.delete_document_vectors", return_value=True):
        doc_svc = DocumentService(storage=storage)
        with pytest.raises(HTTPException) as exc_rb:
            doc_svc.delete_document(mock_db, doc_id, owner_id=owner_a)
        assert exc_rb.value.status_code == 500
        assert "vectors and stored file were removed" in exc_rb.value.detail.lower()
        assert "rollback also encountered an error" in exc_rb.value.detail.lower()

    # Subsequent retry succeeds cleanly when absent Storage file returns False
    mock_db.rollback.side_effect = None
    with patch("app.services.document_service.delete_document_vectors", return_value=True):
        doc_svc = DocumentService(storage=storage)
        doc_svc.delete_document(mock_db, doc_id, owner_id=owner_a)
    assert mock_db.commit.call_count == 3


def test_delete_document_does_not_hold_db_transaction_during_external_calls(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'del_tx.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    tx_during_qdrant: list[bool] = []
    tx_during_storage: list[bool] = []

    try:
        owner_a = uuid.uuid4()
        doc_id = uuid.uuid4()
        storage = StorageService(base_dir=str(tmp_path / "storage"))
        stored_name = storage.save_file(doc_id, "sample.txt", b"hello")

        with SessionLocal() as db:
            db.add(User(id=owner_a, full_name="Alice", email="alice@example.com", is_active=True))
            db.add(
                Document(
                    id=doc_id,
                    owner_id=owner_a,
                    title="sample.txt",
                    original_filename="sample.txt",
                    stored_filename=stored_name,
                    file_type="txt",
                    file_size=5,
                    source_type="file",
                    status="completed",
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
            )
            db.commit()

        with SessionLocal() as db:
            orig_del_file = storage.delete_document_file

            def check_qdrant(**kwargs):
                tx_during_qdrant.append(db.in_transaction())
                return True

            def check_storage(**kwargs):
                tx_during_storage.append(db.in_transaction())
                return orig_del_file(**kwargs)

            with (
                patch("app.services.document_service.delete_document_vectors", side_effect=check_qdrant),
                patch.object(storage, "delete_document_file", side_effect=check_storage),
            ):
                DocumentService(storage=storage).delete_document(db, doc_id, owner_id=owner_a)

            assert tx_during_qdrant == [False]
            assert tx_during_storage == [False]
            assert db.get(Document, doc_id) is None
    finally:
        engine.dispose()


def test_unauthorized_user_cannot_delete_document(tmp_path):
    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()
    doc_id = uuid.uuid4()
    storage = StorageService(base_dir=str(tmp_path / "storage"))
    doc = _make_doc(doc_id, owner_a, f"{doc_id}_sample.txt")

    mock_db = MagicMock()
    mock_db.get.return_value = doc
    mock_qdrant = MagicMock()

    with patch("app.services.qdrant_service.get_qdrant_client", return_value=mock_qdrant):
        doc_svc = DocumentService(storage=storage)
        with pytest.raises(HTTPException) as exc_info:
            doc_svc.delete_document(mock_db, doc_id, owner_id=owner_b)
        assert exc_info.value.status_code == 403

    mock_qdrant.delete.assert_not_called()
    mock_db.delete.assert_not_called()
