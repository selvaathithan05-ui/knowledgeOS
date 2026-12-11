from fastapi import APIRouter

from app.core.config import settings
from app.schemas.health import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse, summary="Health Check")
async def health_check() -> HealthResponse:
    """Return service health status, version, and environment."""
    return HealthResponse(
        status="ok",
        service="knowledgeos-backend",
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
    )
