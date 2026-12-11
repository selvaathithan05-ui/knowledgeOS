from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Literal
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.conversations.schemas import ConversationSession, ConversationTurn
from app.core.config import settings
from app.core.logging import get_logger
from app.database.models.conversation import Conversation
from app.database.models.message import Message
from app.database.models.workspace import Workspace

logger = get_logger(__name__)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ConversationService:
    """PostgreSQL-backed conversation and message manager with strict owner/workspace isolation."""

    def __init__(self, history_limit: int | None = None) -> None:
        # Ephemeral fallback map used ONLY when legacy unit tests invoke RAGPipelineService without a DB session.
        self._sessions: dict[str, ConversationSession] = {}
        self._lock = Lock()
        self._history_limit = (
            history_limit
            if history_limit is not None
            else settings.RAG_CONVERSATION_HISTORY_LIMIT
        )

    @staticmethod
    def derive_title(question: str, max_length: int = 80) -> str:
        """Derive a clean, bounded conversation title from the opening user question."""
        normalized = " ".join((question or "").split())
        if not normalized:
            return "New Conversation"
        if len(normalized) <= max_length:
            return normalized
        return normalized[: max_length - 3].rstrip() + "..."

    def _validate_workspace_access(
        self,
        db: Session,
        workspace_id: uuid.UUID | None,
        owner_id: uuid.UUID,
    ) -> None:
        if workspace_id is None:
            return
        ws = db.scalars(
            select(Workspace).where(
                Workspace.id == workspace_id,
                Workspace.owner_id == owner_id,
            )
        ).first()
        if not ws:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this workspace.",
            )

    def create_conversation(
        self,
        db: Session,
        owner_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
        title: str | None = None,
    ) -> Conversation:
        """Create and persist a new conversation owned by owner_id."""
        self._validate_workspace_access(db, workspace_id, owner_id)
        now = datetime.now(timezone.utc)
        conv = Conversation(
            id=uuid.uuid4(),
            owner_id=owner_id,
            workspace_id=workspace_id,
            title=title.strip() if title and title.strip() else "New Conversation",
            created_at=now,
            updated_at=now,
        )
        try:
            db.add(conv)
            db.commit()
            return conv
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Failed to create conversation: %s", exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist conversation.",
            ) from exc

    def get_conversation(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        owner_id: uuid.UUID,
    ) -> Conversation:
        """Retrieve a conversation scoped strictly to owner_id; never leaks other users' IDs."""
        conv = db.scalars(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.owner_id == owner_id,
            )
        ).first()
        if not conv:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        return conv

    def get_message_count(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        owner_id: uuid.UUID,
    ) -> int:
        """Count messages in an owner-verified conversation."""
        self.get_conversation(db, conversation_id, owner_id)
        return int(
            db.scalar(
                select(func.count(Message.id)).where(
                    Message.conversation_id == conversation_id
                )
            )
            or 0
        )

    def list_conversations(
        self,
        db: Session,
        owner_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[tuple[Conversation, int]], int]:
        """Return paginated conversations owned by owner_id along with message counts."""
        if workspace_id is not None:
            self._validate_workspace_access(db, workspace_id, owner_id)

        filters = [Conversation.owner_id == owner_id]
        if workspace_id is not None:
            filters.append(Conversation.workspace_id == workspace_id)

        total = int(
            db.scalar(select(func.count(Conversation.id)).where(*filters)) or 0
        )

        msg_count_subq = (
            select(
                Message.conversation_id.label("conv_id"),
                func.count(Message.id).label("msg_count"),
            )
            .group_by(Message.conversation_id)
            .subquery()
        )
        rows = db.execute(
            select(
                Conversation,
                func.coalesce(msg_count_subq.c.msg_count, 0).label("message_count"),
            )
            .outerjoin(
                msg_count_subq,
                Conversation.id == msg_count_subq.c.conv_id,
            )
            .where(*filters)
            .order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()

        return [(row[0], int(row[1] or 0)) for row in rows], total

    def save_message(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        owner_id: uuid.UUID,
        role: Literal["user", "assistant"],
        content: str,
        citations: list[dict] | None = None,
        retrieval_metadata: dict | None = None,
    ) -> Message:
        """Persist a single message in an owner-verified conversation and bump updated_at."""
        if role not in ("user", "assistant"):
            raise ValueError("Message role must be 'user' or 'assistant'.")

        conv = self.get_conversation(db, conversation_id, owner_id)

        latest_ts = db.scalar(
            select(func.max(Message.created_at)).where(
                Message.conversation_id == conv.id
            )
        )
        now = datetime.now(timezone.utc)
        if latest_ts is not None:
            latest_utc = _ensure_utc(latest_ts)
            if now <= latest_utc:
                now = latest_utc + timedelta(microseconds=1)

        msg = Message(
            id=uuid.uuid4(),
            conversation_id=conv.id,
            role=role,
            content=content,
            citations=list(citations or []),
            retrieval_metadata=retrieval_metadata,
            created_at=now,
        )
        conv.updated_at = now
        try:
            db.add(msg)
            db.commit()
            return msg
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Failed to save message: %s", exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist conversation message.",
            ) from exc

    def get_messages(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        owner_id: uuid.UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Message], int]:
        """Return paginated chronological messages for an owner-verified conversation."""
        conv = self.get_conversation(db, conversation_id, owner_id)
        total = int(
            db.scalar(
                select(func.count(Message.id)).where(Message.conversation_id == conv.id)
            )
            or 0
        )
        items = list(
            db.scalars(
                select(Message)
                .where(Message.conversation_id == conv.id)
                .order_by(Message.created_at.asc(), Message.id.asc())
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return items, total

    def get_recent_history_turns(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        owner_id: uuid.UUID,
        limit: int | None = None,
    ) -> list[ConversationTurn]:
        """Load the latest bounded conversation turns in chronological order for LLM prompts."""
        conv = self.get_conversation(db, conversation_id, owner_id)
        max_turns = (limit if limit is not None else self._history_limit) * 2
        recent_desc = list(
            db.scalars(
                select(Message)
                .where(Message.conversation_id == conv.id)
                .order_by(Message.created_at.desc(), Message.id.desc())
                .limit(max_turns)
            ).all()
        )
        recent_desc.reverse()
        return [
            ConversationTurn(
                role=msg.role,  # type: ignore[arg-type]
                content=msg.content,
                created_at=msg.created_at,
            )
            for msg in recent_desc
        ]

    def update_conversation(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        owner_id: uuid.UUID,
        title: str | None = None,
        workspace_id: uuid.UUID | None = None,
        update_workspace: bool = False,
    ) -> Conversation:
        """Update title and/or workspace on an owner-verified conversation."""
        conv = self.get_conversation(db, conversation_id, owner_id)
        if title is not None:
            conv.title = title.strip()
        if update_workspace:
            self._validate_workspace_access(db, workspace_id, owner_id)
            conv.workspace_id = workspace_id
        conv.updated_at = datetime.now(timezone.utc)
        try:
            db.commit()
            return conv
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Failed to update conversation: %s", exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to update conversation.",
            ) from exc

    def delete_conversation(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        owner_id: uuid.UUID,
    ) -> None:
        """Delete an owner-verified conversation and cascade-delete all its messages."""
        conv = self.get_conversation(db, conversation_id, owner_id)
        try:
            db.delete(conv)
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Failed to delete conversation: %s", exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to delete conversation.",
            ) from exc

    def rollback_failed_turn(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        owner_id: uuid.UUID,
        user_message_id: uuid.UUID,
        delete_conversation: bool = False,
    ) -> None:
        """Cleanly remove an unanswered user message (and empty new conversation) after generation failure."""
        try:
            if db.in_transaction():
                db.rollback()
            conv = db.scalars(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.owner_id == owner_id,
                )
            ).first()
            if not conv:
                return
            if delete_conversation:
                db.delete(conv)
            else:
                msg = db.scalars(
                    select(Message).where(
                        Message.id == user_message_id,
                        Message.conversation_id == conv.id,
                    )
                ).first()
                if msg:
                    db.delete(msg)
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.warning("Compensation cleanup after failed turn failed: %s", exc.__class__.__name__)

    # ------------------------------------------------------------------
    # Ephemeral unit-test helpers (only invoked when db is None)
    # ------------------------------------------------------------------

    def resolve_conversation_id(self, conversation_id: str | None) -> str:
        """Return a sanitized conversation ID or allocate a new UUID4 (no-DB unit tests only)."""
        if conversation_id and conversation_id.strip():
            return conversation_id.strip()
        return str(uuid.uuid4())

    def get_history(
        self,
        conversation_id: str,
        owner_id: uuid.UUID | None = None,
    ) -> list[ConversationTurn]:
        """Return bounded ephemeral turn history when running without a database session."""
        with self._lock:
            session = self._sessions.get(conversation_id)
            if not session:
                return []
            if owner_id is not None and session.owner_id != owner_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to access this conversation.",
                )
            return list(session.turns[-self._history_limit :])

    def append_exchange(
        self,
        conversation_id: str,
        question: str,
        answer: str,
        owner_id: uuid.UUID | None = None,
    ) -> None:
        """Record an ephemeral exchange when running without a database session."""
        with self._lock:
            session = self._sessions.get(conversation_id)
            if not session:
                session = ConversationSession(
                    conversation_id=conversation_id,
                    owner_id=owner_id,
                )
                self._sessions[conversation_id] = session
            elif owner_id is not None and session.owner_id != owner_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to access this conversation.",
                )
            session.turns.append(ConversationTurn(role="user", content=question))
            session.turns.append(ConversationTurn(role="assistant", content=answer))
            if len(session.turns) > self._history_limit * 2:
                session.turns = session.turns[-(self._history_limit * 2) :]

    def clear_conversation(
        self,
        conversation_id: str,
        owner_id: uuid.UUID | None = None,
    ) -> None:
        """Remove an ephemeral conversation when running without a database session."""
        with self._lock:
            session = self._sessions.get(conversation_id)
            if session and owner_id is not None and session.owner_id != owner_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to delete this conversation.",
                )
            self._sessions.pop(conversation_id, None)
