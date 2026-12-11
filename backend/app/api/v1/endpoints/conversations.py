import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.v1.endpoints.ask import get_conversation_service, get_rag_pipeline_service
from app.conversations.schemas import (
    ConversationCreateRequest,
    ConversationDeleteResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationMessageRequest,
    ConversationResponse,
    ConversationUpdateRequest,
    MessageListResponse,
    MessageResponse,
)
from app.conversations.service import ConversationService
from app.core.rate_limiter import rate_limit_ai
from app.database.models.user import User
from app.database.session import get_db
from app.rag.pipeline import RAGPipelineService
from app.schemas.rag import AskRequest, AskResponse

router = APIRouter(prefix="/conversations", tags=["Conversations"])


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new persistent conversation",
)
def create_conversation(
    request: ConversationCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
):
    conv = service.create_conversation(
        db=db,
        owner_id=current_user.id,
        workspace_id=request.workspace_id,
        title=request.title,
    )
    return ConversationResponse(
        id=conv.id,
        owner_id=conv.owner_id,
        workspace_id=conv.workspace_id,
        title=conv.title,
        message_count=0,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.get(
    "",
    response_model=ConversationListResponse,
    summary="List authenticated user's conversations with pagination",
)
def list_conversations(
    workspace_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
):
    rows, total = service.list_conversations(
        db=db,
        owner_id=current_user.id,
        workspace_id=workspace_id,
        limit=limit,
        offset=offset,
    )
    items = [
        ConversationResponse(
            id=conv.id,
            owner_id=conv.owner_id,
            workspace_id=conv.workspace_id,
            title=conv.title,
            message_count=msg_count,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )
        for conv, msg_count in rows
    ]
    return ConversationListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Retrieve a conversation and its chronological message history",
)
def get_conversation(
    conversation_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
):
    conv = service.get_conversation(db=db, conversation_id=conversation_id, owner_id=current_user.id)
    messages, total_messages = service.get_messages(
        db=db,
        conversation_id=conversation_id,
        owner_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return ConversationDetailResponse(
        conversation=ConversationResponse(
            id=conv.id,
            owner_id=conv.owner_id,
            workspace_id=conv.workspace_id,
            title=conv.title,
            message_count=total_messages,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        ),
        messages=[MessageResponse.model_validate(m) for m in messages],
        total_messages=total_messages,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{conversation_id}/messages",
    response_model=MessageListResponse,
    summary="Retrieve paginated chronological messages for a conversation",
)
def list_conversation_messages(
    conversation_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
):
    messages, total = service.get_messages(
        db=db,
        conversation_id=conversation_id,
        owner_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return MessageListResponse(
        items=[MessageResponse.model_validate(m) for m in messages],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{conversation_id}/messages",
    response_model=AskResponse,
    dependencies=[Depends(rate_limit_ai)],
    summary="Continue an existing conversation with a grounded RAG question",
)
def continue_conversation(
    conversation_id: uuid.UUID,
    request: ConversationMessageRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    pipeline: RAGPipelineService = Depends(get_rag_pipeline_service),
):
    ask_req = AskRequest(
        question=request.question,
        conversation_id=str(conversation_id),
        filters=request.filters,
        response_config=request.response_config,
    )
    return pipeline.ask(ask_req, owner_id=current_user.id, db=db)


@router.patch(
    "/{conversation_id}",
    response_model=ConversationResponse,
    summary="Update conversation title or workspace",
)
def update_conversation(
    conversation_id: uuid.UUID,
    request: ConversationUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
):
    fields_set = request.model_fields_set
    conv = service.update_conversation(
        db=db,
        conversation_id=conversation_id,
        owner_id=current_user.id,
        title=request.title if "title" in fields_set else None,
        workspace_id=request.workspace_id if "workspace_id" in fields_set else None,
        update_workspace="workspace_id" in fields_set,
    )
    msg_count = service.get_message_count(db=db, conversation_id=conv.id, owner_id=current_user.id)
    return ConversationResponse(
        id=conv.id,
        owner_id=conv.owner_id,
        workspace_id=conv.workspace_id,
        title=conv.title,
        message_count=msg_count,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.delete(
    "/{conversation_id}",
    response_model=ConversationDeleteResponse,
    summary="Delete a conversation and all its messages",
)
def delete_conversation(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
):
    service.delete_conversation(db=db, conversation_id=conversation_id, owner_id=current_user.id)
    return ConversationDeleteResponse(deleted=True, conversation_id=conversation_id)
