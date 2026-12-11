from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.rate_limiter import rate_limit_ai
from app.database.models.user import User
from app.schemas.search import SearchRequest, SearchResponse
from app.services.search.retrieval_service import RetrievalService

router = APIRouter(prefix="/search", tags=["Search"])


def get_retrieval_service() -> RetrievalService:
    return RetrievalService()


@router.post(
    "",
    response_model=SearchResponse,
    dependencies=[Depends(rate_limit_ai)],
    summary="Semantic search over indexed document chunks",
)
def semantic_search(
    request: SearchRequest,
    current_user: User = Depends(get_current_user),
    service: RetrievalService = Depends(get_retrieval_service),
):
    return service.search(request, owner_id=current_user.id)
