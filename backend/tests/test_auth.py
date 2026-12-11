from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
import uuid

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request

from app.api.deps import get_current_user
from app.conversations.service import ConversationService
from app.database.models.document import Document
from app.database.models.user import User
from app.rag.answer_generator import AnswerGenerator
from app.rag.pipeline import RAGPipelineService
from app.schemas.auth import ChangePasswordRequest, LoginRequest, RegisterRequest, UserResponse
from app.schemas.rag import AskRequest
from app.schemas.search import SearchFilters, SearchRequest
from app.schemas.document import DocumentChunk
from app.services.auth.auth_service import AuthService
from app.services.auth.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    token_blocklist,
    verify_password,
)
from app.services.document_service import DocumentService
from app.services.embedding.pipeline import EmbeddingPipelineService
from app.services.qdrant_service import upsert_document_chunks
from app.services.search.filters import build_qdrant_filter
from app.services.search.retrieval_service import RetrievalService
from app.services.storage_service import StorageService


def _fake_request(headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/auth/me",
        "headers": headers or [],
    }
    return Request(scope)


def _make_user(email: str = "ada@example.com", password: str = "Secret123") -> User:
    return User(
        id=uuid.uuid4(),
        full_name="Ada Lovelace",
        email=email,
        hashed_password=hash_password(password),
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def test_password_hashing_and_schema_validation():
    hashed = hash_password("StrongPass1")
    assert hashed != "StrongPass1"
    assert verify_password("StrongPass1", hashed) is True
    assert verify_password("WrongPass1", hashed) is False

    with pytest.raises(ValidationError):
        RegisterRequest(full_name="Ada", email="not-an-email", password="StrongPass1")
    with pytest.raises(ValidationError):
        RegisterRequest(full_name="Ada", email="ada@example.com", password="weak")


def test_register_duplicate_login_and_change_password():
    service = AuthService()
    users_by_email: dict[str, User] = {}

    mock_db = MagicMock()
    mock_db.scalar.side_effect = lambda stmt: users_by_email.get(
        str(stmt.whereclause.right.value)
    )
    mock_db.add.side_effect = lambda u: users_by_email.__setitem__(u.email, u)

    user = service.register(
        mock_db,
        RegisterRequest(full_name="Ada Lovelace", email="Ada@Example.com", password="Password1"),
    )
    assert user.email == "ada@example.com"
    assert user.hashed_password != "Password1"

    public = UserResponse.model_validate(user).model_dump()
    assert "hashed_password" not in public

    # Duplicate email rejection
    with pytest.raises(HTTPException) as dup_exc:
        service.register(
            mock_db,
            RegisterRequest(full_name="Ada Two", email="ada@example.com", password="Password1"),
        )
    assert dup_exc.value.status_code == 409

    # Successful login
    authed = service.authenticate(mock_db, LoginRequest(email="ada@example.com", password="Password1"))
    assert authed.id == user.id

    # Incorrect password
    with pytest.raises(HTTPException) as bad_pw:
        service.authenticate(mock_db, LoginRequest(email="ada@example.com", password="WrongPassword1"))
    assert bad_pw.value.status_code == 401

    # Change password
    service.change_password(
        mock_db,
        user,
        ChangePasswordRequest(current_password="Password1", new_password="NewPassword2"),
    )
    assert verify_password("NewPassword2", user.hashed_password) is True


def test_jwt_validation_expiration_revocation_and_unauthenticated_access(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "local")
    user = _make_user()
    token, exp = create_access_token(user.id, user.email)
    claims = decode_access_token(token)
    assert claims["sub"] == str(user.id)

    # Protected dependency without token -> 401
    mock_db = MagicMock()
    with pytest.raises(HTTPException) as no_auth:
        get_current_user(_fake_request(), db=mock_db)
    assert no_auth.value.status_code == 401

    # Valid Bearer token resolves user
    mock_db.get.return_value = user
    resolved = get_current_user(
        _fake_request([(b"authorization", f"Bearer {token}".encode())]),
        db=mock_db,
    )
    assert resolved.id == user.id

    # Invalid token -> 401
    with pytest.raises(HTTPException) as bad_tok:
        get_current_user(_fake_request([(b"authorization", b"Bearer invalid.jwt.token")]), db=mock_db)
    assert bad_tok.value.status_code == 401

    # Expired token -> TokenError
    expired_token, _ = create_access_token(user.id, user.email, expires_delta=timedelta(seconds=-5))
    with pytest.raises(TokenError, match="expired"):
        decode_access_token(expired_token)

    # Logout blocklist revocation -> TokenError
    token_blocklist.revoke(claims["jti"], exp)
    with pytest.raises(TokenError, match="revoked"):
        decode_access_token(token)


def test_document_and_embedding_ownership_isolation(tmp_path):
    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()
    doc_id = uuid.uuid4()

    doc = Document(
        id=doc_id,
        owner_id=owner_a,
        title="secret.txt",
        original_filename="secret.txt",
        stored_filename=f"{doc_id}_secret.txt",
        file_type="txt",
        file_size=12,
        source_type="file",
        status="completed",
    )
    mock_db = MagicMock()
    mock_db.get.return_value = doc

    doc_service = DocumentService(storage=StorageService(base_dir=str(tmp_path / "storage")))
    assert doc_service.get_document(mock_db, doc_id, owner_id=owner_a).id == doc_id

    # User B cannot read, delete, or embed User A's document
    with pytest.raises(HTTPException) as exc_get:
        doc_service.get_document(mock_db, doc_id, owner_id=owner_b)
    assert exc_get.value.status_code == 403

    with pytest.raises(HTTPException) as exc_del:
        doc_service.delete_document(mock_db, doc_id, owner_id=owner_b)
    assert exc_del.value.status_code == 403

    emb_pipeline = EmbeddingPipelineService(storage=StorageService(base_dir=str(tmp_path / "storage")))
    with pytest.raises(HTTPException) as exc_emb:
        emb_pipeline.embed_document(mock_db, doc_id, owner_id=owner_b)
    assert exc_emb.value.status_code == 403


def test_conversation_and_qdrant_cross_user_isolation():
    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()

    # Qdrant payload includes owner_id and search filter always forces owner_id
    mock_qdrant = MagicMock()
    chunks = [DocumentChunk(chunk_id=str(uuid.uuid4()), chunk_index=0, content="hi", page_number=1, char_count=2)]
    upsert_document_chunks(
        document_id=uuid.uuid4(),
        original_filename="a.txt",
        chunks=chunks,
        vectors=[[0.1, 0.2]],
        collection_name="test_col",
        client=mock_qdrant,
        owner_id=owner_a,
        file_type="txt",
    )
    upserted_point = mock_qdrant.upsert.call_args.kwargs["points"][0]
    assert upserted_point.payload["owner_id"] == str(owner_a)

    # Even if User B specifies User A's document_id in filters, Qdrant filter enforces owner_id == User B
    doc_a_id = uuid.uuid4()
    q_filter = build_qdrant_filter(SearchFilters(document_id=doc_a_id), owner_id=owner_b)
    assert q_filter is not None
    keys = {cond.key: cond.match.value for cond in q_filter.must}
    assert keys["owner_id"] == str(owner_b)
    assert keys["document_id"] == str(doc_a_id)

    # RetrievalService forwards owner_id to Qdrant query
    mock_provider = MagicMock()
    mock_provider.dimension = 2
    mock_provider.embed_text.return_value = [0.1, 0.2]
    mock_qdrant.query_points.return_value.points = []
    retrieval = RetrievalService(provider=mock_provider, qdrant_client=mock_qdrant)
    retrieval.search(SearchRequest(query="secret"), owner_id=owner_b)
    sent_filter = mock_qdrant.query_points.call_args.kwargs["query_filter"]
    assert any(c.key == "owner_id" and c.match.value == str(owner_b) for c in sent_filter.must)

    # Conversation isolation: User B cannot hijack User A's conversation_id
    conv = ConversationService()
    pipeline = RAGPipelineService(
        retrieval_service=retrieval,
        answer_generator=AnswerGenerator(provider=MagicMock()),
        conversation_service=conv,
    )
    pipeline.ask(AskRequest(question="My question", conversation_id="shared-id"), owner_id=owner_a)
    with pytest.raises(HTTPException) as conv_exc:
        pipeline.ask(AskRequest(question="Hijack?", conversation_id="shared-id"), owner_id=owner_b)
    assert conv_exc.value.status_code == 403
