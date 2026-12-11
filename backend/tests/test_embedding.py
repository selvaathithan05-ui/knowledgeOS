import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.database.models.document import Document
from app.schemas.document import DocumentChunk
from app.services.embedding.pipeline import EmbeddingPipelineService
from app.core.config import Settings
from app.services.embedding.provider import (
    EmbeddingError,
    GeminiEmbeddingProvider,
    OpenAIEmbeddingProvider,
    get_embedding_provider,
)
from app.services.qdrant_service import ensure_collection_exists, upsert_document_chunks
from app.services.storage_service import StorageService


def test_openai_provider_success():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "data": [
            {"index": 1, "embedding": [0.2, 0.3]},
            {"index": 0, "embedding": [0.1, 0.2]},
        ]
    }
    with patch("app.core.http_client.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.post.return_value = mock_resp
        provider = OpenAIEmbeddingProvider(api_key="test-key", model_name="text-embedding-3-small", dimension=2)
        vectors = provider.embed_texts(["first", "second"])
        assert vectors == [[0.1, 0.2], [0.2, 0.3]]


def test_gemini_provider_success():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"embeddings": [{"values": [0.5, 0.6]}]}
    with patch("app.core.http_client.httpx.Client") as mock_client:
        mock_post = mock_client.return_value.__enter__.return_value.post
        mock_post.return_value = mock_resp
        provider = GeminiEmbeddingProvider(api_key="test-key", model_name="gemini-embedding-001", dimension=2)

        doc_vectors = provider.embed_texts(["hello"], task_type="RETRIEVAL_DOCUMENT")
        assert doc_vectors == [[0.5, 0.6]]
        doc_payload = mock_post.call_args.kwargs["json"]["requests"][0]
        assert doc_payload["model"] == "models/gemini-embedding-001"
        assert doc_payload["taskType"] == "RETRIEVAL_DOCUMENT"
        assert doc_payload["outputDimensionality"] == 2

        query_vec = provider.embed_text("search query")
        assert query_vec == [0.5, 0.6]
        query_payload = mock_post.call_args.kwargs["json"]["requests"][0]
        assert query_payload["taskType"] == "RETRIEVAL_QUERY"
        assert query_payload["outputDimensionality"] == 2


def test_gemini_settings_factory_and_finite_validation(monkeypatch):
    from app.core import config as cfg_mod

    monkeypatch.setattr(cfg_mod.settings, "EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setattr(cfg_mod.settings, "EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setattr(cfg_mod.settings, "EMBEDDING_DIMENSION", 1536)
    monkeypatch.setattr(cfg_mod.settings, "GOOGLE_API_KEY", "test-gemini-key")

    provider = get_embedding_provider()
    assert isinstance(provider, GeminiEmbeddingProvider)
    assert provider.model_name == "gemini-embedding-001"
    assert provider.dimension == 1536

    # Reject non-finite values (NaN)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"embeddings": [{"values": [0.1, float("nan")]}]}
    with patch("app.core.http_client.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.post.return_value = mock_resp
        p2 = GeminiEmbeddingProvider(api_key="test-key", dimension=2)
        with pytest.raises(EmbeddingError, match="Non-finite"):
            p2.embed_texts(["hello"])


def test_provider_retries_on_429_and_fails_after_max_retries():
    mock_resp = MagicMock()
    mock_resp.status_code = 429
    with (
        patch("app.core.http_client.httpx.Client") as mock_client,
        patch("app.core.http_client.time.sleep") as mock_sleep,
    ):
        mock_client.return_value.__enter__.return_value.post.return_value = mock_resp
        provider = OpenAIEmbeddingProvider(api_key="test-key", dimension=2)
        with pytest.raises(EmbeddingError, match="failed after"):
            provider.embed_texts(["hello"])
        assert mock_sleep.call_count >= 1


def test_qdrant_ensure_collection_and_upsert():
    mock_qdrant = MagicMock()
    mock_qdrant.get_collections.return_value.collections = []

    name = ensure_collection_exists(vector_size=1536, collection_name="test_col", client=mock_qdrant)
    assert name == "test_col"
    mock_qdrant.create_collection.assert_called_once()

    doc_id = uuid.uuid4()
    chunks = [
        DocumentChunk(chunk_id=str(uuid.uuid4()), chunk_index=0, content="hello", page_number=1, char_count=5)
    ]
    count = upsert_document_chunks(
        document_id=doc_id,
        original_filename="test.txt",
        chunks=chunks,
        vectors=[[0.1] * 1536],
        collection_name="test_col",
        client=mock_qdrant,
    )
    assert count == 1
    mock_qdrant.upsert.assert_called_once()


def test_embedding_pipeline_updates_status_and_handles_failure(tmp_path):
    storage = StorageService(base_dir=str(tmp_path / "storage"))
    doc_id = uuid.uuid4()
    stored = storage.save_file(doc_id, "sample.txt", b"KnowledgeOS Stage 5 test content.")

    doc = Document(
        id=doc_id,
        title="sample.txt",
        original_filename="sample.txt",
        stored_filename=stored,
        file_type="txt",
        file_size=33,
        source_type="file",
        status="completed",
        page_count=1,
        char_count=33,
        chunk_count=1,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    mock_db = MagicMock()
    mock_db.get.return_value = doc

    mock_provider = MagicMock()
    mock_provider.dimension = 1536
    mock_provider.embed_texts.return_value = [[0.1] * 1536]

    with (
        patch("app.services.embedding.pipeline.ensure_collection_exists") as mock_ensure,
        patch("app.services.embedding.pipeline.upsert_document_chunks", return_value=1) as mock_upsert,
    ):
        pipeline = EmbeddingPipelineService(storage=storage, provider=mock_provider)
        result = pipeline.embed_document(mock_db, doc_id)
        assert result.embedding_status == "completed"
        assert result.embedded_chunk_count == 1
        assert result.embedding_error is None
        mock_ensure.assert_called_once_with(vector_size=1536)
        mock_upsert.assert_called_once()

    # Now test provider failure
    mock_provider.embed_texts.side_effect = EmbeddingError("Rate limit exceeded")
    with patch("app.services.embedding.pipeline.ensure_collection_exists"):
        pipeline = EmbeddingPipelineService(storage=storage, provider=mock_provider)
        with pytest.raises(HTTPException) as exc_info:
            pipeline.embed_document(mock_db, doc_id, force=True)
        assert exc_info.value.status_code == 502
        assert doc.embedding_status == "failed"
        assert "Rate limit exceeded" in (doc.embedding_error or "")


def test_single_text_and_empty_text_rejection():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"data": [{"index": 0, "embedding": [0.1, 0.2]}]}
    with patch("app.core.http_client.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.post.return_value = mock_resp
        provider = OpenAIEmbeddingProvider(api_key="test-key", dimension=2)
        assert provider.embed_text("hello") == [0.1, 0.2]
        with pytest.raises(EmbeddingError, match="empty text"):
            provider.embed_text("   ")


def test_dimension_mismatch_raises_embedding_error():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]}
    with patch("app.core.http_client.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.post.return_value = mock_resp
        provider = OpenAIEmbeddingProvider(api_key="test-key", dimension=2)
        with pytest.raises(EmbeddingError, match="dimension mismatch"):
            provider.embed_texts(["hello"])


def test_duplicate_processing_protection(tmp_path):
    storage = StorageService(base_dir=str(tmp_path / "storage"))
    doc_id = uuid.uuid4()
    doc = Document(
        id=doc_id,
        title="done.txt",
        original_filename="done.txt",
        stored_filename="done.txt",
        file_type="txt",
        file_size=10,
        source_type="file",
        status="completed",
        embedding_status="completed",
        embedded_chunk_count=1,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    mock_db = MagicMock()
    mock_db.get.return_value = doc
    mock_provider = MagicMock()

    pipeline = EmbeddingPipelineService(storage=storage, provider=mock_provider)
    result = pipeline.embed_document(mock_db, doc_id)
    assert result.embedding_status == "completed"
    mock_provider.embed_texts.assert_not_called()


def _make_completed_txt_doc(storage: StorageService, text: str, owner_id: uuid.UUID | None = None) -> Document:
    doc_id = uuid.uuid4()
    stored = storage.save_file(doc_id, "multi.txt", text.encode("utf-8"))
    return Document(
        id=doc_id,
        owner_id=owner_id or uuid.uuid4(),
        title="multi.txt",
        original_filename="multi.txt",
        stored_filename=stored,
        file_type="txt",
        file_size=len(text.encode("utf-8")),
        source_type="file",
        status="completed",
        page_count=1,
        char_count=len(text),
        chunk_count=3,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def test_multibatch_embedding_deterministic_ids_and_force_prune(tmp_path, monkeypatch):
    from app.core import config as cfg_mod

    monkeypatch.setattr(cfg_mod.settings, "CHUNK_SIZE", 40)
    monkeypatch.setattr(cfg_mod.settings, "CHUNK_OVERLAP", 0)
    monkeypatch.setattr(cfg_mod.settings, "EMBEDDING_BATCH_SIZE", 2)

    storage = StorageService(base_dir=str(tmp_path / "storage"))
    doc = _make_completed_txt_doc(storage, "Alpha beta gamma. Delta epsilon zeta. Eta theta iota. Kappa lambda.")

    mock_db = MagicMock()
    mock_db.get.return_value = doc

    mock_provider = MagicMock()
    mock_provider.dimension = 4
    mock_provider.embed_texts.side_effect = lambda texts, task_type=None: [[0.1, 0.2, 0.3, 0.4] for _ in texts]

    # Simulate an isolated Qdrant store preserving points across documents/owners
    other_owner_id = uuid.uuid4()
    other_doc_id = uuid.uuid4()
    qdrant_store: dict[str, dict] = {
        "unrelated-point": {"document_id": str(other_doc_id), "owner_id": str(other_owner_id)},
        "stale-point-id": {"document_id": str(doc.id), "owner_id": str(doc.owner_id)},
    }

    def fake_upsert(document_id, original_filename, chunks, vectors, owner_id=None, workspace_id=None, file_type=None):
        for c in chunks:
            qdrant_store[c.chunk_id] = {"document_id": str(document_id), "owner_id": str(owner_id)}
        return len(chunks)

    def fake_prune(document_id, keep_point_ids, owner_id=None):
        keep = set(keep_point_ids)
        for pid in list(qdrant_store.keys()):
            meta = qdrant_store[pid]
            if meta["document_id"] == str(document_id) and meta["owner_id"] == str(owner_id) and pid not in keep:
                qdrant_store.pop(pid)
        return True

    with (
        patch("app.services.embedding.pipeline.ensure_collection_exists"),
        patch("app.services.embedding.pipeline.snapshot_document_vectors", return_value=[]),
        patch("app.services.embedding.pipeline.upsert_document_chunks", side_effect=fake_upsert),
        patch("app.services.embedding.pipeline.prune_obsolete_document_vectors", side_effect=fake_prune) as mock_prune,
    ):
        pipeline = EmbeddingPipelineService(storage=storage, provider=mock_provider)
        res1 = pipeline.embed_document(mock_db, doc.id, owner_id=doc.owner_id)
        assert res1.embedding_status == "completed"
        first_count = res1.embedded_chunk_count
        assert first_count >= 2
        ids_after_first = {k for k, v in qdrant_store.items() if v["document_id"] == str(doc.id)}
        assert "stale-point-id" in ids_after_first

        # Force re-embedding reuses deterministic IDs and prunes stale points without touching other docs
        res2 = pipeline.embed_document(mock_db, doc.id, force=True, owner_id=doc.owner_id)
        assert res2.embedding_status == "completed"
        assert res2.embedded_chunk_count == first_count
        mock_prune.assert_called_once()
        assert "stale-point-id" not in qdrant_store
        assert "unrelated-point" in qdrant_store


def test_embedding_generation_failure_never_mutates_qdrant_and_upsert_failure_cleans_up(tmp_path, monkeypatch):
    from app.core import config as cfg_mod
    from app.services.qdrant_service import VectorStoreError

    monkeypatch.setattr(cfg_mod.settings, "CHUNK_SIZE", 35)
    monkeypatch.setattr(cfg_mod.settings, "CHUNK_OVERLAP", 0)
    monkeypatch.setattr(cfg_mod.settings, "EMBEDDING_BATCH_SIZE", 1)

    storage = StorageService(base_dir=str(tmp_path / "storage"))
    doc = _make_completed_txt_doc(storage, "First chunk text here. Second chunk text here. Third chunk text here.")

    mock_db = MagicMock()
    mock_db.get.return_value = doc

    mock_provider = MagicMock()
    mock_provider.dimension = 4

    # Part 1: Later batch fails during Gemini embedding generation -> ZERO Qdrant upserts occur
    mock_provider.embed_texts.side_effect = [
        [[0.1, 0.2, 0.3, 0.4]],
        EmbeddingError("Quota temporarily exceeded"),
    ]
    with (
        patch("app.services.embedding.pipeline.ensure_collection_exists") as mock_ensure,
        patch("app.services.embedding.pipeline.upsert_document_chunks") as mock_upsert,
    ):
        pipeline = EmbeddingPipelineService(storage=storage, provider=mock_provider)
        with pytest.raises(HTTPException) as exc_info:
            pipeline.embed_document(mock_db, doc.id, owner_id=doc.owner_id)
        assert exc_info.value.status_code == 502
        assert doc.embedding_status == "failed"
        assert doc.embedded_chunk_count == 0
        assert "Quota temporarily exceeded" in (doc.embedding_error or "")
        mock_ensure.assert_not_called()
        mock_upsert.assert_not_called()

    # Part 2: Embedding succeeds, first Qdrant upsert succeeds, second Qdrant upsert fails -> partial cleanup runs
    doc.embedding_status = "pending"
    mock_provider.embed_texts.side_effect = lambda texts, task_type=None: [[0.1, 0.2, 0.3, 0.4] for _ in texts]
    inserted: list[str] = []

    def upsert_then_fail(document_id, original_filename, chunks, vectors, owner_id=None, workspace_id=None, file_type=None):
        if inserted:
            raise VectorStoreError("Qdrant batch 2 failed")
        inserted.extend(c.chunk_id for c in chunks)
        return len(chunks)

    with (
        patch("app.services.embedding.pipeline.ensure_collection_exists"),
        patch("app.services.embedding.pipeline.upsert_document_chunks", side_effect=upsert_then_fail),
        patch("app.services.embedding.pipeline.delete_document_point_ids", return_value=True) as mock_cleanup,
    ):
        pipeline = EmbeddingPipelineService(storage=storage, provider=mock_provider)
        with pytest.raises(HTTPException) as exc_qdrant:
            pipeline.embed_document(mock_db, doc.id, owner_id=doc.owner_id)
        assert exc_qdrant.value.status_code == 502
        assert doc.embedding_status == "failed"
        assert doc.embedded_chunk_count == 0
        assert "Qdrant batch 2 failed" in (doc.embedding_error or "")
        mock_cleanup.assert_called_once_with(
            document_id=doc.id,
            point_ids=inserted,
            owner_id=doc.owner_id,
        )

    # Part 3: When partial cleanup itself fails -> surfaced clearly in embedding_error
    doc.embedding_status = "pending"
    inserted.clear()
    with (
        patch("app.services.embedding.pipeline.ensure_collection_exists"),
        patch("app.services.embedding.pipeline.upsert_document_chunks", side_effect=upsert_then_fail),
        patch("app.services.embedding.pipeline.delete_document_point_ids", side_effect=VectorStoreError("Qdrant cleanup failed")),
    ):
        pipeline = EmbeddingPipelineService(storage=storage, provider=mock_provider)
        with pytest.raises(HTTPException) as exc_cleanup:
            pipeline.embed_document(mock_db, doc.id, owner_id=doc.owner_id)
        assert exc_cleanup.value.status_code == 502
        assert doc.embedding_status == "failed"
        assert doc.embedded_chunk_count == 0
        assert "Partial vector cleanup also failed" in (doc.embedding_error or "")


def test_direct_qdrant_filter_construction_for_point_ids_and_prune():
    from qdrant_client.models import FieldCondition, FilterSelector, HasIdCondition, MatchValue
    from app.services.qdrant_service import VectorStoreError, delete_document_point_ids, prune_obsolete_document_vectors

    doc_id = uuid.uuid4()
    owner_id = uuid.uuid4()
    mock_qdrant = MagicMock()

    # Empty ID list for delete_document_point_ids skips Qdrant call safely
    assert delete_document_point_ids(doc_id, [], owner_id=owner_id, client=mock_qdrant) is True
    mock_qdrant.delete.assert_not_called()

    # delete_document_point_ids verifies must=[document_id, owner_id, HasIdCondition]
    target_ids = ["id-1", "id-2"]
    assert delete_document_point_ids(doc_id, target_ids, owner_id=owner_id, collection_name="knowledgeos_chunks", client=mock_qdrant) is True
    selector = mock_qdrant.delete.call_args.kwargs["points_selector"]
    assert isinstance(selector, FilterSelector)
    must_conds = selector.filter.must
    assert any(isinstance(c, FieldCondition) and c.key == "document_id" and c.match == MatchValue(value=str(doc_id)) for c in must_conds)
    assert any(isinstance(c, FieldCondition) and c.key == "owner_id" and c.match == MatchValue(value=str(owner_id)) for c in must_conds)
    has_id_conds = [c for c in must_conds if isinstance(c, HasIdCondition)]
    assert len(has_id_conds) == 1
    assert set(has_id_conds[0].has_id) == set(target_ids)

    # prune_obsolete_document_vectors verifies must=[document_id, owner_id] and must_not=[HasIdCondition]
    mock_qdrant.reset_mock()
    keep_ids = ["keep-1"]
    assert prune_obsolete_document_vectors(doc_id, keep_ids, owner_id=owner_id, collection_name="knowledgeos_chunks", client=mock_qdrant) is True
    prune_selector = mock_qdrant.delete.call_args.kwargs["points_selector"]
    assert any(isinstance(c, FieldCondition) and c.key == "document_id" and c.match == MatchValue(value=str(doc_id)) for c in prune_selector.filter.must)
    assert any(isinstance(c, FieldCondition) and c.key == "owner_id" and c.match == MatchValue(value=str(owner_id)) for c in prune_selector.filter.must)
    assert len(prune_selector.filter.must_not) == 1
    assert isinstance(prune_selector.filter.must_not[0], HasIdCondition)
    assert prune_selector.filter.must_not[0].has_id == ["keep-1"]

    # Empty keep_ids prunes all points scoped only to document_id + owner_id
    mock_qdrant.reset_mock()
    assert prune_obsolete_document_vectors(doc_id, [], owner_id=owner_id, collection_name="knowledgeos_chunks", client=mock_qdrant) is True
    prune_all_selector = mock_qdrant.delete.call_args.kwargs["points_selector"]
    assert not prune_all_selector.filter.must_not

    # Errors are raised as VectorStoreError (never swallowed)
    mock_qdrant.delete.side_effect = RuntimeError("Qdrant connection reset")
    with pytest.raises(VectorStoreError, match="RuntimeError"):
        delete_document_point_ids(doc_id, target_ids, owner_id=owner_id, client=mock_qdrant)
    with pytest.raises(VectorStoreError, match="RuntimeError"):
        prune_obsolete_document_vectors(doc_id, keep_ids, owner_id=owner_id, client=mock_qdrant)


def test_real_memory_qdrant_force_reembed_recovery_retry_and_tx_boundaries(tmp_path, monkeypatch):
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, PointStruct, VectorParams
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.core import config as cfg_mod
    from app.database.base import Base
    from app.database.models.user import User

    monkeypatch.setattr(cfg_mod.settings, "CHUNK_SIZE", 35)
    monkeypatch.setattr(cfg_mod.settings, "CHUNK_OVERLAP", 0)
    monkeypatch.setattr(cfg_mod.settings, "EMBEDDING_BATCH_SIZE", 1)
    monkeypatch.setattr(cfg_mod.settings, "QDRANT_COLLECTION_NAME", "test_real_recovery")

    engine = create_engine(f"sqlite:///{tmp_path / 'emb.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    qdrant = QdrantClient(":memory:")
    qdrant.create_collection("test_real_recovery", vectors_config=VectorParams(size=4, distance=Distance.COSINE))

    try:
        owner_a = uuid.uuid4()
        owner_b = uuid.uuid4()
        other_doc_id = uuid.uuid4()
        doc_id = uuid.uuid4()

        storage = StorageService(base_dir=str(tmp_path / "storage"))
        stored = storage.save_file(doc_id, "helios.txt", b"Alpha chunk one text. Beta chunk two text. Gamma chunk three text.")

        # Seed unrelated document for owner_a and same doc_id-style isolation for owner_b
        other_pid = str(uuid.uuid4())
        qdrant.upsert(
            "test_real_recovery",
            points=[
                PointStruct(id=other_pid, vector=[0.9, 0.1, 0.0, 0.0], payload={"document_id": str(other_doc_id), "owner_id": str(owner_a), "content": "other doc"}),
            ],
        )

        with SessionLocal() as db:
            db.add(User(id=owner_a, full_name="Alice", email="alice@example.com", is_active=True))
            db.add(User(id=owner_b, full_name="Bob", email="bob@example.com", is_active=True))
            db.add(
                Document(
                    id=doc_id,
                    owner_id=owner_a,
                    title="helios.txt",
                    original_filename="helios.txt",
                    stored_filename=stored,
                    file_type="txt",
                    file_size=64,
                    source_type="file",
                    status="completed",
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
            )
            db.commit()

        # Check DB session is NOT in_transaction during Gemini embed calls and initial embedding succeeds
        tx_states_during_embed: list[bool] = []
        with SessionLocal() as db:
            class TxInspectingProvider:
                model_name = "gemini-embedding-001"
                dimension = 4

                def __init__(self, vec: list[float]) -> None:
                    self.vec = vec

                def embed_text(self, text: str, task_type: str | None = None) -> list[float]:
                    return list(self.vec)

                def embed_texts(self, texts: list[str], task_type: str | None = None) -> list[list[float]]:
                    tx_states_during_embed.append(db.in_transaction())
                    return [list(self.vec) for _ in texts]

            # 1. Owner B cannot embed Owner A's document
            pipeline = EmbeddingPipelineService(storage=storage, provider=TxInspectingProvider([1.0, 0.0, 0.0, 0.0]), qdrant_client=qdrant)
            with pytest.raises(HTTPException) as exc_403:
                pipeline.embed_document(db, doc_id, owner_id=owner_b)
            assert exc_403.value.status_code == 403

            # 2. First multi-batch embedding succeeds
            res1 = pipeline.embed_document(db, doc_id, owner_id=owner_a)
            assert res1.embedding_status == "completed"
            assert res1.embedded_chunk_count >= 2
            assert all(state is False for state in tx_states_during_embed)

            # Capture exact original vectors from Qdrant before force re-embedding
            recs_before, _ = qdrant.scroll("test_real_recovery", with_payload=True, with_vectors=True)
            orig_doc_vecs = {str(r.id): list(r.vector) for r in recs_before if r.payload.get("document_id") == str(doc_id)}
            assert len(orig_doc_vecs) == res1.embedded_chunk_count

            # 3. Force re-embedding fails after batch 0 Qdrant upsert (batch 1 fails) -> prior vectors MUST be restored!
            orig_upsert = qdrant.upsert
            upsert_calls = {"n": 0}

            def fail_second_upsert(*args, **kwargs):
                upsert_calls["n"] += 1
                if upsert_calls["n"] == 2:
                    raise RuntimeError("Qdrant transient write failure on batch 2")
                return orig_upsert(*args, **kwargs)

            pipeline_force = EmbeddingPipelineService(storage=storage, provider=TxInspectingProvider([0.0, 1.0, 0.0, 0.0]), qdrant_client=qdrant)
            with patch.object(qdrant, "upsert", side_effect=fail_second_upsert):
                with pytest.raises(HTTPException) as exc_force_fail:
                    pipeline_force.embed_document(db, doc_id, force=True, owner_id=owner_a)
                assert exc_force_fail.value.status_code == 502

            refetched = db.get(Document, doc_id)
            assert refetched.embedding_status == "failed"
            assert refetched.embedded_chunk_count == len(orig_doc_vecs)
            assert "restored" in (refetched.embedding_error or "").lower()

            # Verify actual Qdrant points match original [1,0,0,0] vectors ([0,1,0,0] overwrite was reverted!)
            recs_after_fail, _ = qdrant.scroll("test_real_recovery", with_payload=True, with_vectors=True)
            restored_vecs = {str(r.id): list(r.vector) for r in recs_after_fail if r.payload.get("document_id") == str(doc_id)}
            assert set(restored_vecs.keys()) == set(orig_doc_vecs.keys())
            assert all(restored_vecs[pid] == pytest.approx(orig_doc_vecs[pid], abs=1e-4) for pid in orig_doc_vecs)

            # 4. Seed an orphaned stale point for doc_id, then retry with force=False -> reconciles & cleans up orphan!
            orphan_pid = str(uuid.uuid4())
            qdrant.upsert(
                "test_real_recovery",
                points=[PointStruct(id=orphan_pid, vector=[0.0, 0.0, 1.0, 0.0], payload={"document_id": str(doc_id), "owner_id": str(owner_a)})],
            )
            res_retry = pipeline_force.embed_document(db, doc_id, force=False, owner_id=owner_a)
            assert res_retry.embedding_status == "completed"
            assert res_retry.embedded_chunk_count == len(orig_doc_vecs)

            recs_final, _ = qdrant.scroll("test_real_recovery", with_payload=True, with_vectors=True)
            final_ids = {str(r.id) for r in recs_final}
            assert orphan_pid not in final_ids
            assert other_pid in final_ids
            doc_final_vecs = [r.vector for r in recs_final if r.payload.get("document_id") == str(doc_id)]
            assert len(doc_final_vecs) == len(orig_doc_vecs)
            assert all(v[1] == pytest.approx(1.0, abs=1e-4) for v in doc_final_vecs)
    finally:
        engine.dispose()


def _setup_sqlite_emb_doc(tmp_path, doc_text: str, embedding_status: str = "completed", embedded_count: int = 3):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.base import Base
    from app.database.models.user import User

    engine = create_engine(f"sqlite:///{tmp_path / 'emb_hardening.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    owner_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    storage = StorageService(base_dir=str(tmp_path / "storage"))
    stored = storage.save_file(doc_id, "spec.txt", doc_text.encode("utf-8"))

    with SessionLocal() as db:
        db.add(User(id=owner_id, full_name="Alice", email="alice@example.com", is_active=True))
        db.add(
            Document(
                id=doc_id,
                owner_id=owner_id,
                title="spec.txt",
                original_filename="spec.txt",
                stored_filename=stored,
                file_type="txt",
                file_size=len(doc_text.encode("utf-8")),
                source_type="file",
                status="completed",
                chunk_count=embedded_count,
                embedding_status=embedding_status,
                embedded_chunk_count=embedded_count,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

    return engine, SessionLocal, storage, owner_id, doc_id


def test_consecutive_force_reembed_failures_preserve_healthy_vectors_in_memory_qdrant(tmp_path, monkeypatch):
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, PointStruct, VectorParams
    from app.core import config as cfg_mod

    monkeypatch.setattr(cfg_mod.settings, "CHUNK_SIZE", 26)
    monkeypatch.setattr(cfg_mod.settings, "CHUNK_OVERLAP", 0)
    monkeypatch.setattr(cfg_mod.settings, "EMBEDDING_BATCH_SIZE", 2)
    monkeypatch.setattr(cfg_mod.settings, "QDRANT_COLLECTION_NAME", "test_consecutive_force")

    doc_text = "Part one facts here. Part two facts here. Part three facts ok."
    engine, SessionLocal, storage, owner_id, doc_id = _setup_sqlite_emb_doc(
        tmp_path, doc_text, embedding_status="pending", embedded_count=0
    )
    qdrant = QdrantClient(":memory:")
    qdrant.create_collection("test_consecutive_force", vectors_config=VectorParams(size=4, distance=Distance.COSINE))

    other_pid = str(uuid.uuid4())
    qdrant.upsert(
        "test_consecutive_force",
        points=[
            PointStruct(
                id=other_pid,
                vector=[0.0, 0.0, 1.0, 0.0],
                payload={"document_id": str(uuid.uuid4()), "owner_id": str(owner_id), "content": "unrelated"},
            )
        ],
    )

    try:
        class ConstProvider:
            model_name = "gemini-embedding-001"
            dimension = 4

            def __init__(self, vec: list[float]) -> None:
                self.vec = vec

            def embed_text(self, text: str, task_type: str | None = None) -> list[float]:
                return list(self.vec)

            def embed_texts(self, texts: list[str], task_type: str | None = None) -> list[list[float]]:
                return [list(self.vec) for _ in texts]

        with SessionLocal() as db:
            # 1. Start with completed document containing 3 healthy Qdrant points (batch 0 = 2, batch 1 = 1)
            initial = EmbeddingPipelineService(
                storage=storage, provider=ConstProvider([1.0, 0.0, 0.0, 0.0]), qdrant_client=qdrant
            ).embed_document(db, doc_id, owner_id=owner_id)
            assert initial.embedding_status == "completed"
            assert initial.embedded_chunk_count == 3

            recs_0, _ = qdrant.scroll("test_consecutive_force", with_payload=True, with_vectors=True)
            orig_points = {
                str(r.id): (list(r.vector), dict(r.payload))
                for r in recs_0
                if r.payload.get("document_id") == str(doc_id)
            }
            assert len(orig_points) == 3

            # Helper that lets batch 0 upsert succeed and fails batch 1 upsert
            orig_upsert = qdrant.upsert

            def make_batch1_fail():
                calls = {"n": 0}

                def _side_effect(*args, **kwargs):
                    calls["n"] += 1
                    if calls["n"] == 2:
                        raise RuntimeError("Qdrant batch 1 outage")
                    return orig_upsert(*args, **kwargs)

                return _side_effect

            # 2-6. First force=True failure -> batch 0 upserts, batch 1 fails -> original 3 points & payloads restored
            p_retry = EmbeddingPipelineService(
                storage=storage, provider=ConstProvider([0.0, 1.0, 0.0, 0.0]), qdrant_client=qdrant
            )
            with patch.object(qdrant, "upsert", side_effect=make_batch1_fail()):
                with pytest.raises(HTTPException) as exc1:
                    p_retry.embed_document(db, doc_id, force=True, owner_id=owner_id)
                assert exc1.value.status_code == 502

            doc_after_1 = db.get(Document, doc_id)
            assert doc_after_1.embedding_status == "failed"
            assert doc_after_1.embedded_chunk_count == 3

            recs_1, _ = qdrant.scroll("test_consecutive_force", with_payload=True, with_vectors=True)
            after_1 = {
                str(r.id): (list(r.vector), dict(r.payload))
                for r in recs_1
                if r.payload.get("document_id") == str(doc_id)
            }
            assert set(after_1.keys()) == set(orig_points.keys())
            for pid, (vec, payload) in orig_points.items():
                assert after_1[pid][0] == pytest.approx(vec, abs=1e-4)
                assert after_1[pid][1] == payload

            # 7-10. Second consecutive force=True failure -> batch 0 upserts again, batch 1 fails again -> STILL restored!
            with patch.object(qdrant, "upsert", side_effect=make_batch1_fail()):
                with pytest.raises(HTTPException) as exc2:
                    p_retry.embed_document(db, doc_id, force=True, owner_id=owner_id)
                assert exc2.value.status_code == 502

            doc_after_2 = db.get(Document, doc_id)
            assert doc_after_2.embedding_status == "failed"
            assert doc_after_2.embedded_chunk_count == 3

            recs_2, _ = qdrant.scroll("test_consecutive_force", with_payload=True, with_vectors=True)
            after_2 = {
                str(r.id): (list(r.vector), dict(r.payload))
                for r in recs_2
                if r.payload.get("document_id") == str(doc_id)
            }
            assert set(after_2.keys()) == set(orig_points.keys())
            for pid, (vec, payload) in orig_points.items():
                assert after_2[pid][0] == pytest.approx(vec, abs=1e-4)
                assert after_2[pid][1] == payload
            assert any(str(r.id) == other_pid for r in recs_2)
    finally:
        engine.dispose()


def test_pre_upsert_snapshot_first_batch_and_restore_failure_paths(tmp_path, monkeypatch):
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, VectorParams
    from app.core import config as cfg_mod
    from app.services.qdrant_service import VectorStoreError, restore_document_vectors

    monkeypatch.setattr(cfg_mod.settings, "CHUNK_SIZE", 26)
    monkeypatch.setattr(cfg_mod.settings, "CHUNK_OVERLAP", 0)
    monkeypatch.setattr(cfg_mod.settings, "EMBEDDING_BATCH_SIZE", 1)
    monkeypatch.setattr(cfg_mod.settings, "QDRANT_COLLECTION_NAME", "test_failure_paths")

    doc_text = "Alpha chunk one. Beta chunk two. Gamma chunk three."
    engine, SessionLocal, storage, owner_id, doc_id = _setup_sqlite_emb_doc(
        tmp_path, doc_text, embedding_status="completed", embedded_count=3
    )
    qdrant = QdrantClient(":memory:")
    qdrant.create_collection("test_failure_paths", vectors_config=VectorParams(size=4, distance=Distance.COSINE))

    class OkProvider:
        model_name = "gemini-embedding-001"
        dimension = 4

        def embed_text(self, text: str, task_type: str | None = None) -> list[float]:
            return [1.0, 0.0, 0.0, 0.0]

        def embed_texts(self, texts: list[str], task_type: str | None = None) -> list[list[float]]:
            return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    class FailProvider:
        model_name = "gemini-embedding-001"
        dimension = 4

        def embed_text(self, text: str, task_type: str | None = None) -> list[float]:
            raise EmbeddingError("Gemini 429 rate limit")

        def embed_texts(self, texts: list[str], task_type: str | None = None) -> list[list[float]]:
            raise EmbeddingError("Gemini 429 rate limit")

    try:
        with SessionLocal() as db:
            # A. Pre-upsert Gemini embedding failure preserves original embedded_chunk_count=3
            with pytest.raises(HTTPException) as exc_gem:
                EmbeddingPipelineService(
                    storage=storage, provider=FailProvider(), qdrant_client=qdrant
                ).embed_document(db, doc_id, force=True, owner_id=owner_id)
            assert exc_gem.value.status_code == 502
            d1 = db.get(Document, doc_id)
            assert d1.embedding_status == "failed"
            assert d1.embedded_chunk_count == 3
            assert "Gemini 429 rate limit" in (d1.embedding_error or "")

            # Restore completed status for next case
            d1.embedding_status = "completed"
            db.commit()

            # B. Snapshot failure -> Qdrant upsert never starts, embedded_chunk_count=3 preserved, error accurate
            with (
                patch("app.services.embedding.pipeline.snapshot_document_vectors", side_effect=VectorStoreError("Snapshot timeout")),
                patch("app.services.embedding.pipeline.upsert_document_chunks") as mock_upsert,
            ):
                with pytest.raises(HTTPException) as exc_snap:
                    EmbeddingPipelineService(
                        storage=storage, provider=OkProvider(), qdrant_client=qdrant
                    ).embed_document(db, doc_id, force=True, owner_id=owner_id)
                assert exc_snap.value.status_code == 502
                mock_upsert.assert_not_called()
            d2 = db.get(Document, doc_id)
            assert d2.embedding_status == "failed"
            assert d2.embedded_chunk_count == 3
            assert "Snapshot timeout" in (d2.embedding_error or "")

            # Seed real 3 points cleanly via initial completed run
            d2.embedding_status = "pending"
            d2.embedded_chunk_count = 0
            db.commit()
            res_ok = EmbeddingPipelineService(
                storage=storage, provider=OkProvider(), qdrant_client=qdrant
            ).embed_document(db, doc_id, owner_id=owner_id)
            assert res_ok.embedded_chunk_count == 3

            # C. First Qdrant batch upsert fails -> pre-existing 3 vectors untouched, cleanup not invoked, count preserved
            with (
                patch.object(qdrant, "upsert", side_effect=RuntimeError("Qdrant write denied on batch 0")),
                patch("app.services.embedding.pipeline.delete_document_point_ids") as mock_del_pts,
            ):
                with pytest.raises(HTTPException) as exc_b0:
                    EmbeddingPipelineService(
                        storage=storage, provider=OkProvider(), qdrant_client=qdrant
                    ).embed_document(db, doc_id, force=True, owner_id=owner_id)
                assert exc_b0.value.status_code == 502
                mock_del_pts.assert_not_called()
            d3 = db.get(Document, doc_id)
            assert d3.embedding_status == "failed"
            assert d3.embedded_chunk_count == 3
            assert "Vector store upsert failed" in (d3.embedding_error or "")
            recs_b0, _ = qdrant.scroll("test_failure_paths")
            assert len(recs_b0) == 3

            # D. Restore failure (including incomplete batch restore) after mid-batch upsert failure -> reported clearly
            orig_upsert = qdrant.upsert
            upsert_seq = {"n": 0}

            def fail_batch2_then_fail_restore_batch2(*args, **kwargs):
                upsert_seq["n"] += 1
                # Calls 1 & 2 succeed (upserting batch 0 & 1), call 3 fails (batch 2 upsert),
                # call 4 succeeds (restore batch 0), call 5 fails (restore batch 1 -> incomplete restore!).
                if upsert_seq["n"] in (3, 5):
                    raise RuntimeError("Qdrant failure during write/restore")
                return orig_upsert(*args, **kwargs)

            with patch.object(qdrant, "upsert", side_effect=fail_batch2_then_fail_restore_batch2):
                with pytest.raises(HTTPException) as exc_rest_fail:
                    EmbeddingPipelineService(
                        storage=storage, provider=OkProvider(), qdrant_client=qdrant
                    ).embed_document(db, doc_id, force=True, owner_id=owner_id)
                assert exc_rest_fail.value.status_code == 502
            d4 = db.get(Document, doc_id)
            assert d4.embedding_status == "failed"
            assert d4.embedded_chunk_count == 0
            err_lower = (d4.embedding_error or "").lower()
            assert "vector store upsert failed" in err_lower
            assert "incomplete vector restoration" in err_lower

            # E. Direct batch-size check on restore_document_vectors
            mock_qdrant = MagicMock()
            sample_pts = [MagicMock(id=f"p{i}", vector=[1.0, 0.0, 0.0, 0.0], payload={}) for i in range(5)]
            restored_total = restore_document_vectors(sample_pts, collection_name="test_failure_paths", client=mock_qdrant, batch_size=2)
            assert restored_total == 5
            assert mock_qdrant.upsert.call_count == 3
    finally:
        engine.dispose()
