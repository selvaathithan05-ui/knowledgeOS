from fastapi import APIRouter

from app.api.v1.endpoints import ask, auth, conversations, database_health, documents, health, search

api_router = APIRouter()
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(database_health.router)
api_router.include_router(auth.router)
api_router.include_router(documents.router)
api_router.include_router(search.router)
api_router.include_router(ask.router)
api_router.include_router(conversations.router)
