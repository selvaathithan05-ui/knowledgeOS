from datetime import datetime, timezone
import uuid
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.database.models.user import User
from app.schemas.auth import ChangePasswordRequest, LoginRequest, RegisterRequest
from app.services.auth.security import hash_password, verify_password
from app.services.auth.supabase_auth import SupabaseAuthClient, SupabaseAuthSession

logger = get_logger(__name__)


class AuthService:
    """Handles user registration, authentication, password updates, and Supabase profile sync."""

    def sync_supabase_user(
        self,
        db: Session,
        user_id: uuid.UUID,
        email: str,
        full_name: str,
    ) -> User:
        """Ensure public.users contains a matching profile row for auth.users.id (no password stored)."""
        normalized_email = email.lower().strip()
        user = db.get(User, user_id)
        if user:
            changed = False
            if user.email != normalized_email:
                user.email = normalized_email
                changed = True
            if full_name and user.full_name != full_name:
                user.full_name = full_name
                changed = True
            if changed:
                db.commit()
                db.refresh(user)
            return user

        existing_by_email = db.scalar(select(User).where(User.email == normalized_email))
        if existing_by_email:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists with a different user ID.",
            )

        now = datetime.now(timezone.utc)
        user = User(
            id=user_id,
            full_name=full_name or normalized_email.split("@")[0],
            email=normalized_email,
            hashed_password=None,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    def signup_supabase(
        self,
        db: Session,
        payload: RegisterRequest,
        supabase_client: SupabaseAuthClient,
    ) -> tuple[User, SupabaseAuthSession]:
        session = supabase_client.signup(
            email=payload.email.lower().strip(),
            password=payload.password,
            full_name=payload.full_name,
        )
        user = self.sync_supabase_user(
            db=db,
            user_id=session.user_id,
            email=session.email,
            full_name=session.full_name,
        )
        return user, session

    def login_supabase(
        self,
        db: Session,
        payload: LoginRequest,
        supabase_client: SupabaseAuthClient,
    ) -> tuple[User, SupabaseAuthSession]:
        session = supabase_client.login(
            email=payload.email.lower().strip(),
            password=payload.password,
        )
        user = self.sync_supabase_user(
            db=db,
            user_id=session.user_id,
            email=session.email,
            full_name=session.full_name,
        )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is inactive.",
            )
        return user, session

    def register(self, db: Session, payload: RegisterRequest) -> User:
        normalized_email = payload.email.lower().strip()
        existing = db.scalar(select(User).where(User.email == normalized_email))
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        now = datetime.now(timezone.utc)
        user = User(
            id=uuid.uuid4(),
            full_name=payload.full_name,
            email=normalized_email,
            hashed_password=hash_password(payload.password),
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    def authenticate(self, db: Session, payload: LoginRequest) -> User:
        normalized_email = payload.email.lower().strip()
        user = db.scalar(select(User).where(User.email == normalized_email))
        if not user or not user.hashed_password or not verify_password(payload.password, user.hashed_password):
            logger.warning("Failed login attempt for email=%s", normalized_email)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is inactive.",
            )
        return user

    def change_password(
        self,
        db: Session,
        user: User,
        payload: ChangePasswordRequest,
    ) -> None:
        if not user.hashed_password or not verify_password(payload.current_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect.",
            )
        user.hashed_password = hash_password(payload.new_password)
        db.commit()
        db.refresh(user)
