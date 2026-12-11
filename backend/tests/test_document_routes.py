from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_current_user
from app.api.v1.endpoints.documents import get_document_service, get_embedding_pipeline_service
from app.database.base import Base
from app.database.models.document import Document
from app.database.models.user import User
from app.database.session import get_db
from app.main import app
from app.services.document_service import DocumentService
from app.services.qdrant_service import VectorStoreError
from app.services.storage_service import StorageError, StorageService


def _setup_sqlite_route_env(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'doc_routes.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()
    doc_id = uuid.uuid4()

    storage = StorageService(base_dir=str(tmp_path / "storage"))
    stored_name = storage.save_file(doc_id, "notes.txt", b"Route integration test content.")

    with SessionLocal() as db:
        user_a = User(id=owner_a, full_name="Alice", email="alice@example.com", is_active=True)
        user_b = User(id=owner_b, full_name="Bob", email="bob@example.com", is_active=True)
        db.add_all([user_a, user_b])
        db.add(
            Document(
                id=doc_id,
                owner_id=owner_a,
                title="notes.txt",
                original_filename="notes.txt",
                stored_filename=stored_name,
                file_type="txt",
                file_size=31,
                source_type="file",
                status="completed",
                chunk_count=1,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

    return engine, SessionLocal, storage, owner_a, owner_b, doc_id


def test_delete_document_route_qdrant_and_storage_and_commit_failures_and_ownership(tmp_path):
    engine, SessionLocal, storage, owner_a, owner_b, doc_id = _setup_sqlite_route_env(tmp_path)
    active_user = [User(id=owner_a, full_name="Alice", email="alice@example.com", is_active=True)]

    def override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: active_user[0]
    app.dependency_overrides[get_document_service] = lambda: DocumentService(storage=storage)

    try:
        with TestClient(app) as client:
            # 1. Ownership check -> Bob receives 403
            active_user[0] = User(id=owner_b, full_name="Bob", email="bob@example.com", is_active=True)
            res_forbidden = client.delete(f"/api/v1/documents/{doc_id}")
            assert res_forbidden.status_code == 403

            # Restore Alice
            active_user[0] = User(id=owner_a, full_name="Alice", email="alice@example.com", is_active=True)

            # 2. Qdrant cleanup fails -> HTTP 503, SQLite record preserved
            with patch("app.services.document_service.delete_document_vectors", side_effect=VectorStoreError("Qdrant down")):
                res_503_qdrant = client.delete(f"/api/v1/documents/{doc_id}")
            assert res_503_qdrant.status_code == 503
            assert client.get(f"/api/v1/documents/{doc_id}").status_code == 200

            # 3. Storage cleanup fails -> HTTP 503, SQLite record preserved
            with (
                patch("app.services.document_service.delete_document_vectors", return_value=True),
                patch.object(storage, "delete_document_file", side_effect=StorageError("Storage 503")),
            ):
                res_503_storage = client.delete(f"/api/v1/documents/{doc_id}")
            assert res_503_storage.status_code == 503
            assert "stored file failed" in res_503_storage.json()["message"].lower()
            assert client.get(f"/api/v1/documents/{doc_id}").status_code == 200

            # 4. PostgreSQL commit fails after external cleanup -> HTTP 500 with recovery message, record preserved
            def failing_commit_db():
                db = SessionLocal()
                orig_commit = db.commit
                db.commit = MagicMock(side_effect=RuntimeError("PG commit failed"))  # type: ignore[method-assign]
                try:
                    yield db
                finally:
                    db.commit = orig_commit  # type: ignore[method-assign]
                    db.close()

            app.dependency_overrides[get_db] = failing_commit_db
            with patch("app.services.document_service.delete_document_vectors", return_value=True):
                res_500 = client.delete(f"/api/v1/documents/{doc_id}")
            assert res_500.status_code == 500
            assert "vectors and stored file were removed" in res_500.json()["message"].lower()

            # 5. Restore normal DB -> retry delete succeeds cleanly with HTTP 200 and preserves schema
            app.dependency_overrides[get_db] = override_db
            assert client.get(f"/api/v1/documents/{doc_id}").status_code == 200
            with patch("app.services.document_service.delete_document_vectors", return_value=True):
                res_ok = client.delete(f"/api/v1/documents/{doc_id}")
            assert res_ok.status_code == 200
            body = res_ok.json()
            assert body["id"] == str(doc_id)
            assert body["deleted"] is True
            assert client.get(f"/api/v1/documents/{doc_id}").status_code == 404
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_embed_route_force_query_param_and_ownership(tmp_path):
    engine, SessionLocal, storage, owner_a, owner_b, doc_id = _setup_sqlite_route_env(tmp_path)
    active_user = [User(id=owner_a, full_name="Alice", email="alice@example.com", is_active=True)]

    def override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    with SessionLocal() as db:
        seeded_doc = db.get(Document, doc_id)
        assert seeded_doc is not None

    mock_pipeline = MagicMock()
    mock_pipeline.embed_document.return_value = seeded_doc

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: active_user[0]
    app.dependency_overrides[get_embedding_pipeline_service] = lambda: mock_pipeline

    try:
        with TestClient(app) as client:
            # Default without query parameter passes force=False
            res_default = client.post(f"/api/v1/documents/{doc_id}/embed")
            assert res_default.status_code == 200
            assert mock_pipeline.embed_document.call_args.kwargs["force"] is False
            assert mock_pipeline.embed_document.call_args.kwargs["owner_id"] == owner_a
            assert res_default.json()["id"] == str(doc_id)

            # ?force=true passes force=True
            res_force = client.post(f"/api/v1/documents/{doc_id}/embed?force=true")
            assert res_force.status_code == 200
            assert mock_pipeline.embed_document.call_args.kwargs["force"] is True
            assert mock_pipeline.embed_document.call_args.kwargs["owner_id"] == owner_a

            # Ownership enforcement through real EmbeddingPipelineService -> Bob receives 403
            from app.services.embedding.pipeline import EmbeddingPipelineService

            app.dependency_overrides[get_embedding_pipeline_service] = lambda: EmbeddingPipelineService(storage=storage)
            active_user[0] = User(id=owner_b, full_name="Bob", email="bob@example.com", is_active=True)
            res_forbidden = client.post(f"/api/v1/documents/{doc_id}/embed?force=true")
            assert res_forbidden.status_code == 403
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
