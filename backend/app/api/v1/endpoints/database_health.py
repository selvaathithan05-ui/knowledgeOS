from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.database.session import check_postgres_connection
from app.services.qdrant_service import check_qdrant_connection

router = APIRouter(prefix="/health", tags=["Database Health"])


class DatabaseHealthResponse(BaseModel):
    postgres: str
    qdrant: str


@router.get("/databases", response_model=DatabaseHealthResponse, summary="Database Health Check")
async def database_health_check():
    """Independently check PostgreSQL and Qdrant connectivity without exposing credentials."""
    pg_ok = check_postgres_connection()
    qdrant_ok = check_qdrant_connection()

    payload = DatabaseHealthResponse(
        postgres="ok" if pg_ok else "unavailable",
        qdrant="ok" if qdrant_ok else "unavailable",
    )
    http_status = status.HTTP_200_OK if (pg_ok and qdrant_ok) else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=http_status, content=payload.model_dump())
