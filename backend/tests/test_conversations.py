from contextlib import contextmanager
from unittest.mock import MagicMock
import uuid

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import MetaData, create_engine, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_current_user
from app.api.v1.endpoints.ask import get_conversation_service, get_rag_pipeline_service
from app.conversations.service import ConversationService
from app.core import config as cfg_mod
from app.database.base import Base
from app.database.models.conversation import Conversation
from app.database.models.message import Message
from app.database.models.user import User
from app.database.models.workspace import Workspace
from app.database.session import get_db
from app.llm.base import LLMError, LLMResponse
from app.main import app
from app.rag.answer_generator import AnswerGenerator
from app.rag.pipeline import RAGPipelineService
from app.schemas.search import SearchResponse, SearchResultItem


def _make_sqlite_session_factory(tmp_path):
    db_path = tmp_path / "conversations_test.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def _create_user_and_workspace(db: Session, email: str, ws_name: str = "Workspace") -> tuple[User, Workspace]:
    user = User(
        id=uuid.uuid4(),
        full_name=email.split("@")[0],
        email=email,
        hashed_password=None,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    ws = Workspace(
        id=uuid.uuid4(),
        owner_id=user.id,
        name=ws_name,
        description="Test workspace",
    )
    db.add(ws)
    db.commit()
    db.refresh(ws)
    return user, ws


@contextmanager
def _client_with_overrides(SessionLocal, current_user_ref: list[User] | None, pipeline: RAGPipelineService | None = None):
    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def override_get_conv_service():
        return ConversationService()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_conversation_service] = override_get_conv_service
    if current_user_ref is not None:
        app.dependency_overrides[get_current_user] = lambda: current_user_ref[0]
    if pipeline is not None:
        app.dependency_overrides[get_rag_pipeline_service] = lambda: pipeline

    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def test_alembic_0005_upgrade_and_downgrade_on_disposable_db(tmp_path, monkeypatch):
    db_path = tmp_path / "alembic_disposable.db"
    sqlite_url = f"sqlite:///{db_path}"

    # Build pre-0005 baseline tables cleanly without touching live Supabase.
    engine = create_engine(sqlite_url)
    baseline_meta = MetaData()
    for table_name in ("users", "workspaces", "documents"):
        Base.metadata.tables[table_name].to_metadata(baseline_meta)
    baseline_meta.create_all(engine)
    engine.dispose()

    monkeypatch.setattr(cfg_mod.settings, "SUPABASE_DIRECT_URL", None)
    monkeypatch.setattr(cfg_mod.settings, "SUPABASE_DB_URL", None)
    monkeypatch.setattr(cfg_mod.settings, "DB_SSL_MODE", None)
    monkeypatch.setattr(cfg_mod.settings, "DATABASE_URL", sqlite_url)
    assert cfg_mod.settings.migration_database_url == sqlite_url

    alembic_cfg = Config("alembic.ini")
    command.stamp(alembic_cfg, "0004_supabase_postgres_readiness")
    command.upgrade(alembic_cfg, "0005_conversations_and_messages")

    check_engine = create_engine(sqlite_url)
    insp = inspect(check_engine)
    tables = set(insp.get_table_names())
    assert {"users", "workspaces", "documents", "conversations", "messages"}.issubset(tables)

    conv_indexes = {idx["name"] for idx in insp.get_indexes("conversations")}
    assert {
        "ix_conversations_owner_id",
        "ix_conversations_workspace_id",
        "ix_conversations_updated_at",
        "ix_conversations_owner_updated",
        "ix_conversations_owner_workspace",
    }.issubset(conv_indexes)

    msg_indexes = {idx["name"] for idx in insp.get_indexes("messages")}
    assert {"ix_messages_conversation_id", "ix_messages_conversation_created"}.issubset(msg_indexes)
    check_engine.dispose()

    # Verify clean rollback back to 0004 without disturbing baseline tables
    command.downgrade(alembic_cfg, "0004_supabase_postgres_readiness")
    after_engine = create_engine(sqlite_url)
    after_tables = set(inspect(after_engine).get_table_names())
    assert "conversations" not in after_tables
    assert "messages" not in after_tables
    assert {"users", "workspaces", "documents"}.issubset(after_tables)
    after_engine.dispose()


def test_conversation_service_crud_ordering_pagination_and_cascade_delete(tmp_path):
    engine, SessionLocal = _make_sqlite_session_factory(tmp_path)
    service = ConversationService()

    try:
        with SessionLocal() as db:
            user_a, ws_a = _create_user_and_workspace(db, "alice@example.com", "Alice WS")
            c1 = service.create_conversation(db, owner_id=user_a.id, workspace_id=ws_a.id, title="First Chat")
            c2 = service.create_conversation(db, owner_id=user_a.id, title="Second Chat")

            citations = [
                {
                    "citation_id": 1,
                    "document_id": str(uuid.uuid4()),
                    "document_name": "guide.pdf",
                    "chunk_id": "chunk-1",
                    "page_number": 3,
                    "supporting_text": "Grounded evidence text.",
                    "score": 0.91,
                }
            ]
            service.save_message(db, c1.id, user_a.id, role="user", content="Question 1")
            service.save_message(
                db,
                c1.id,
                user_a.id,
                role="assistant",
                content="Answer 1 [1]",
                citations=citations,
                retrieval_metadata={"grounded": True, "model": "gemini-3.5-flash-lite"},
            )
            service.save_message(db, c1.id, user_a.id, role="user", content="Question 2")
            service.save_message(db, c1.id, user_a.id, role="assistant", content="Answer 2")

            # Verify chronological ordering and pagination on messages
            msgs_page1, total_msgs = service.get_messages(db, c1.id, user_a.id, limit=2, offset=0)
            msgs_page2, _ = service.get_messages(db, c1.id, user_a.id, limit=2, offset=2)
            assert total_msgs == 4
            assert [(m.role, m.content) for m in msgs_page1] == [
                ("user", "Question 1"),
                ("assistant", "Answer 1 [1]"),
            ]
            assert msgs_page1[1].citations[0]["document_name"] == "guide.pdf"
            assert msgs_page1[1].retrieval_metadata == {"grounded": True, "model": "gemini-3.5-flash-lite"}
            assert [(m.role, m.content) for m in msgs_page2] == [
                ("user", "Question 2"),
                ("assistant", "Answer 2"),
            ]

            # c1 had more recent message writes so c1 sorts ahead of c2
            rows, total_convs = service.list_conversations(db, owner_id=user_a.id, limit=1, offset=0)
            assert total_convs == 2
            assert rows[0][0].id == c1.id
            assert rows[0][1] == 4
            rows_p2, _ = service.list_conversations(db, owner_id=user_a.id, limit=1, offset=1)
            assert rows_p2[0][0].id == c2.id

            # Update title
            updated = service.update_conversation(db, c2.id, user_a.id, title="Renamed Chat")
            assert updated.title == "Renamed Chat"

            # Cascade delete cleans up both conversation and all messages
            service.delete_conversation(db, c1.id, user_a.id)
            remaining = db.scalars(select(Message).where(Message.conversation_id == c1.id)).all()
            assert remaining == []
    finally:
        engine.dispose()


def test_persistent_rag_continuity_and_open_transaction_guard(tmp_path):
    engine, SessionLocal = _make_sqlite_session_factory(tmp_path)
    tx_state_during_llm: list[bool] = []

    try:
        with SessionLocal() as db:
            user_a, ws_a = _create_user_and_workspace(db, "alice@example.com", "Alice WS")

        doc_id = str(uuid.uuid4())
        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = SearchResponse(
            query="What is Project Helios?",
            total_results=1,
            top_k=5,
            score_threshold=0.25,
            execution_time_ms=8.0,
            results=[
                SearchResultItem(
                    chunk_id="chunk-helios-1",
                    document_id=doc_id,
                    document_name="helios.pdf",
                    content="Project Helios uses 18 solar nodes in Atacama Sector.",
                    page_number=1,
                    score=0.89,
                )
            ],
        )

        # Wrap AnswerGenerator/LLM so we inspect DB session transaction status inside the external call.
        class TxCheckingLLM:
            def __init__(self, SessionCls) -> None:
                self.calls: list[str] = []
                self.session_ref: Session | None = None

            def generate(self, system_prompt: str, user_prompt: str, temperature: float = 0.1, max_tokens: int = 1024) -> LLMResponse:
                self.calls.append(user_prompt)
                if self.session_ref is not None:
                    tx_state_during_llm.append(self.session_ref.in_transaction())
                return LLMResponse(
                    content="Project Helios operates 18 solar nodes [1].",
                    provider="gemini",
                    model="gemini-3.5-flash-lite",
                    prompt_tokens=40,
                    completion_tokens=12,
                    total_tokens=52,
                )

        llm = TxCheckingLLM(SessionLocal)
        pipeline_instance_1 = RAGPipelineService(
            retrieval_service=mock_retrieval,
            answer_generator=AnswerGenerator(provider=llm),
            conversation_service=ConversationService(),
        )

        def override_get_db():
            db = SessionLocal()
            llm.session_ref = db
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_current_user] = lambda: user_a
        app.dependency_overrides[get_conversation_service] = lambda: ConversationService()
        app.dependency_overrides[get_rag_pipeline_service] = lambda: pipeline_instance_1

        try:
            with TestClient(app) as client:
                r1 = client.post(
                    "/api/v1/ask",
                    json={
                        "question": "How many solar nodes does Project Helios operate?",
                        "filters": {"workspace_id": str(ws_a.id)},
                    },
                )
                assert r1.status_code == 200
                body1 = r1.json()
                conv_id = body1["conversation_id"]
                assert body1["grounded"] is True
                assert body1["sources"][0]["document_name"] == "helios.pdf"
                # Confirm NO DB transaction remained open during the LLM call
                assert tx_state_during_llm == [False]

                # Simulate process restart: instantiate a brand-new RAGPipelineService & ConversationService
                pipeline_instance_2 = RAGPipelineService(
                    retrieval_service=mock_retrieval,
                    answer_generator=AnswerGenerator(provider=llm),
                    conversation_service=ConversationService(),
                )
                app.dependency_overrides[get_rag_pipeline_service] = lambda: pipeline_instance_2

                r2 = client.post(
                    f"/api/v1/conversations/{conv_id}/messages",
                    json={"question": "Where are those nodes located?"},
                )
                assert r2.status_code == 200
                assert "How many solar nodes does Project Helios operate?" in llm.calls[1]

                # Retrieve persisted conversation & verify both turns and citations survive restart
                r_detail = client.get(f"/api/v1/conversations/{conv_id}")
                assert r_detail.status_code == 200
                detail = r_detail.json()
                assert detail["conversation"]["workspace_id"] == str(ws_a.id)
                assert detail["total_messages"] == 4
                assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
                assert detail["messages"][1]["citations"][0]["chunk_id"] == "chunk-helios-1"
                assert detail["messages"][1]["retrieval_metadata"]["grounded"] is True
        finally:
            app.dependency_overrides.clear()
    finally:
        engine.dispose()


def test_conversation_api_security_and_cross_user_isolation(tmp_path):
    engine, SessionLocal = _make_sqlite_session_factory(tmp_path)
    try:
        with SessionLocal() as db:
            user_a, ws_a = _create_user_and_workspace(db, "user_a@example.com", "WS A")
            user_b, ws_b = _create_user_and_workspace(db, "user_b@example.com", "WS B")

        # 1. Unauthenticated requests rejected with 401
        with TestClient(app) as unauth_client:
            assert unauth_client.get("/api/v1/conversations").status_code == 401
            assert unauth_client.post("/api/v1/conversations", json={"title": "Test"}).status_code == 401

        active_user = [user_a]
        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = SearchResponse(
            query="q", total_results=0, top_k=5, score_threshold=0.25, execution_time_ms=1.0, results=[]
        )
        pipeline = RAGPipelineService(
            retrieval_service=mock_retrieval,
            answer_generator=AnswerGenerator(provider=MagicMock()),
            conversation_service=ConversationService(),
        )

        with _client_with_overrides(SessionLocal, active_user, pipeline=pipeline) as client:
            # Create conversation as User A in WS A
            r_create = client.post(
                "/api/v1/conversations",
                json={"title": "Alice Secret Thread", "workspace_id": str(ws_a.id)},
            )
            assert r_create.status_code == 201
            conv_id = r_create.json()["id"]

            # User A cannot create or list inside User B's workspace -> 403
            assert (
                client.post(
                    "/api/v1/conversations",
                    json={"title": "Forbidden", "workspace_id": str(ws_b.id)},
                ).status_code
                == 403
            )
            assert client.get(f"/api/v1/conversations?workspace_id={ws_b.id}").status_code == 403

            # Invalid UUIDs rejected cleanly -> 422
            assert client.get("/api/v1/conversations/not-a-uuid").status_code == 422
            assert (
                client.post(
                    "/api/v1/ask",
                    json={"question": "Hello?", "conversation_id": "not-a-uuid"},
                ).status_code
                == 422
            )

            # Switch identity to User B
            active_user[0] = user_b

            # User B listing sees zero of User A's conversations
            r_list_b = client.get("/api/v1/conversations")
            assert r_list_b.status_code == 200
            assert r_list_b.json()["total"] == 0

            # User B cannot view, update, continue, or delete User A's conversation -> 404 (no existence leak)
            assert client.get(f"/api/v1/conversations/{conv_id}").status_code == 404
            assert client.get(f"/api/v1/conversations/{conv_id}/messages").status_code == 404
            assert (
                client.patch(f"/api/v1/conversations/{conv_id}", json={"title": "Hijacked"}).status_code
                == 404
            )
            assert (
                client.post(
                    f"/api/v1/conversations/{conv_id}/messages",
                    json={"question": "Leak context"},
                ).status_code
                == 404
            )
            assert (
                client.post(
                    "/api/v1/ask",
                    json={"question": "Hijack via /ask", "conversation_id": conv_id},
                ).status_code
                == 404
            )
            assert client.delete(f"/api/v1/conversations/{conv_id}").status_code == 404

            # Switch back to User A and verify conversation & deletion work cleanly
            active_user[0] = user_a
            assert (
                client.post(
                    "/api/v1/ask",
                    json={
                        "question": "Mismatch WS",
                        "conversation_id": conv_id,
                        "filters": {"workspace_id": str(ws_b.id)},
                    },
                ).status_code
                == 403
            )
            assert client.delete(f"/api/v1/conversations/{conv_id}").status_code == 200
            assert client.get(f"/api/v1/conversations/{conv_id}").status_code == 404
    finally:
        engine.dispose()


def test_gemini_failure_does_not_corrupt_history_and_db_error_rolls_back(tmp_path):
    engine, SessionLocal = _make_sqlite_session_factory(tmp_path)
    try:
        with SessionLocal() as db:
            user_a, _ = _create_user_and_workspace(db, "resilient@example.com")

        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = SearchResponse(
            query="q",
            total_results=1,
            top_k=5,
            score_threshold=0.25,
            execution_time_ms=5.0,
            results=[
                SearchResultItem(
                    chunk_id="c1",
                    document_id=str(uuid.uuid4()),
                    document_name="doc.pdf",
                    content="Valid content.",
                    page_number=1,
                    score=0.9,
                )
            ],
        )

        mock_llm = MagicMock()
        mock_llm.generate.side_effect = LLMError("Gemini API outage")

        pipeline = RAGPipelineService(
            retrieval_service=mock_retrieval,
            answer_generator=AnswerGenerator(provider=mock_llm),
            conversation_service=ConversationService(),
        )

        # 1. Generation failure on a brand new conversation cleans up new empty conversation + unanswered turn
        with _client_with_overrides(SessionLocal, [user_a], pipeline=pipeline) as client:
            r_fail_new = client.post("/api/v1/ask", json={"question": "First failing question"})
            assert r_fail_new.status_code == 502

            r_list = client.get("/api/v1/conversations")
            assert r_list.json()["total"] == 0

            # 2. Seed valid turn, then fail follow-up -> existing history stays intact without dangling user turn
            mock_llm.generate.side_effect = None
            mock_llm.generate.return_value = LLMResponse(
                content="Answer [1].", provider="gemini", model="gemini-3.5-flash-lite", total_tokens=20
            )
            r_ok = client.post("/api/v1/ask", json={"question": "Good question"})
            assert r_ok.status_code == 200
            conv_id = r_ok.json()["conversation_id"]

            mock_llm.generate.side_effect = LLMError("Gemini rate limit")
            r_fail_followup = client.post(
                "/api/v1/ask",
                json={"question": "Follow-up that fails", "conversation_id": conv_id},
            )
            assert r_fail_followup.status_code == 502

            detail = client.get(f"/api/v1/conversations/{conv_id}").json()
            assert detail["total_messages"] == 2
            assert [m["content"] for m in detail["messages"]] == ["Good question", "Answer [1]."]

        # 3. Database transaction failure cleanly rolls back and raises HTTP 500
        service = ConversationService()
        broken_db = MagicMock()
        broken_db.commit.side_effect = SQLAlchemyError("connection lost")
        with pytest.raises(HTTPException) as exc_info:
            service.create_conversation(broken_db, owner_id=user_a.id, title="Broken")
        assert exc_info.value.status_code == 500
        broken_db.rollback.assert_called_once()
    finally:
        engine.dispose()


def test_persisted_insufficient_context_conversation_turn_in_sqlite(tmp_path):
    engine, SessionLocal = _make_sqlite_session_factory(tmp_path)
    try:
        with SessionLocal() as db:
            user_a, _ = _create_user_and_workspace(db, "alice_insuff@example.com", "Alice WS")

        doc_id = str(uuid.uuid4())
        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = SearchResponse(
            query="What is Voyager-9 altitude?",
            total_results=1,
            top_k=5,
            score_threshold=0.25,
            execution_time_ms=6.0,
            results=[
                SearchResultItem(
                    chunk_id="chunk-helios-1",
                    document_id=doc_id,
                    document_name="helios.pdf",
                    content="Project Helios uses 18 solar nodes.",
                    page_number=1,
                    score=0.61,
                )
            ],
        )

        mock_llm = MagicMock()
        mock_llm.generate.return_value = LLMResponse(
            content="After checking the uploaded specs, the available documents do not mention Voyager-9 [1]. [INSUFFICIENT_EVIDENCE]",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=25,
            completion_tokens=14,
            total_tokens=39,
        )

        pipeline = RAGPipelineService(
            retrieval_service=mock_retrieval,
            answer_generator=AnswerGenerator(provider=mock_llm),
            conversation_service=ConversationService(),
        )

        with _client_with_overrides(SessionLocal, [user_a], pipeline=pipeline) as client:
            res = client.post("/api/v1/ask", json={"question": "What is Voyager-9 altitude?"})
            assert res.status_code == 200
            conv_id = uuid.UUID(res.json()["conversation_id"])

            # Verify persisted database Message rows directly via SQLAlchemy Session
            with SessionLocal() as verify_db:
                persisted_msgs = list(
                    verify_db.scalars(
                        select(Message)
                        .where(Message.conversation_id == conv_id)
                        .order_by(Message.created_at.asc())
                    ).all()
                )
                assert len(persisted_msgs) == 2
                user_msg, assistant_msg = persisted_msgs
                assert user_msg.role == "user"
                assert user_msg.content == "What is Voyager-9 altitude?"
                assert assistant_msg.role == "assistant"
                assert "INSUFFICIENT_EVIDENCE" not in assistant_msg.content
                assert "[1]" not in assistant_msg.content
                assert assistant_msg.content.endswith("Voyager-9.")
                assert assistant_msg.citations == []
                assert assistant_msg.retrieval_metadata is not None
                assert assistant_msg.retrieval_metadata["insufficient_context"] is True
                assert assistant_msg.retrieval_metadata["grounded"] is False
    finally:
        engine.dispose()
