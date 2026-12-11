from functools import lru_cache
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.conversations.service import ConversationService
from app.core.rate_limiter import rate_limit_ai
from app.database.models.user import User
from app.database.session import get_db
from app.rag.pipeline import RAGPipelineService
from app.schemas.rag import AskRequest, AskResponse

router = APIRouter(prefix="/ask", tags=["RAG"])


@lru_cache
def get_conversation_service() -> ConversationService:
    return ConversationService()


def get_rag_pipeline_service() -> RAGPipelineService:
    return RAGPipelineService(conversation_service=get_conversation_service())


@router.post(
    "",
    response_model=AskResponse,
    dependencies=[Depends(rate_limit_ai)],
    summary="Ask a question and receive a grounded RAG answer with citations",
)
def ask_question(
    request: AskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    pipeline: RAGPipelineService = Depends(get_rag_pipeline_service),
):
    return pipeline.ask(request, owner_id=current_user.id, db=db)
