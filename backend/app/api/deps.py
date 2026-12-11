import uuid
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.models.user import User
from app.database.session import get_db
from app.services.auth.auth_service import AuthService
from app.services.auth.security import TokenError, decode_access_token
from app.services.auth.supabase_auth import decode_supabase_jwt


def extract_raw_token(request: Request) -> str | None:
    """Extract JWT from HttpOnly cookie first, falling back to Authorization Bearer header."""
    cookie_token = request.cookies.get(settings.AUTH_COOKIE_NAME)
    if cookie_token:
        return cookie_token

    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        return auth_header.split(" ", 1)[1].strip()

    return None


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    """Validate the incoming JWT (Supabase or local) and resolve the authenticated User."""
    token = extract_raw_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    use_supabase = settings.AUTH_PROVIDER.lower() == "supabase"

    try:
        payload = decode_supabase_jwt(token) if use_supabase else decode_access_token(token)
        user_id = uuid.UUID(payload["sub"])
    except (TokenError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc) if isinstance(exc, TokenError) else "Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = db.get(User, user_id)
    if not user and use_supabase and payload.get("email"):
        meta = payload.get("user_metadata") or {}
        email = str(payload["email"]).lower()
        full_name = str(meta.get("full_name") or email.split("@")[0])
        user = AuthService().sync_supabase_user(
            db=db,
            user_id=user_id,
            email=email,
            full_name=full_name,
        )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )
    return user
