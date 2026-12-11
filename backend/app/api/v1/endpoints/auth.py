from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import extract_raw_token, get_current_user
from app.core.config import settings
from app.core.rate_limiter import rate_limit_auth
from app.database.models.user import User
from app.database.session import get_db
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    LogoutResponse,
    RegisterRequest,
    UserResponse,
)
from app.services.auth.auth_service import AuthService
from app.services.auth.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    token_blocklist,
)
from app.services.auth.supabase_auth import (
    SupabaseAuthClient,
    decode_supabase_jwt,
    token_revocation_key,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def get_auth_service() -> AuthService:
    return AuthService()


def get_supabase_auth_client() -> SupabaseAuthClient:
    return SupabaseAuthClient()


def _set_auth_cookie(response: Response, token: str, max_age_seconds: int) -> None:
    response.set_cookie(
        key=settings.AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.AUTH_COOKIE_SECURE,
        samesite=settings.AUTH_COOKIE_SAMESITE,
        max_age=max_age_seconds,
        path="/",
    )


def _handle_signup(
    payload: RegisterRequest,
    response: Response,
    db: Session,
    service: AuthService,
    supabase_client: SupabaseAuthClient,
) -> AuthResponse:
    if settings.AUTH_PROVIDER.lower() == "supabase":
        user, session = service.signup_supabase(db, payload, supabase_client)
        if session.access_token:
            _set_auth_cookie(response, session.access_token, session.expires_in)
            msg = "Account created successfully."
        else:
            msg = "Account created. Please check your email to confirm your account before signing in."
        return AuthResponse(
            user=UserResponse.model_validate(user),
            expires_in_minutes=max(1, session.expires_in // 60),
            email_confirmation_required=session.email_confirmation_required,
            message=msg,
        )

    user = service.register(db, payload)
    token, _ = create_access_token(user.id, user.email)
    _set_auth_cookie(response, token, settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    return AuthResponse(
        user=UserResponse.model_validate(user),
        expires_in_minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES,
        email_confirmation_required=False,
        message="Account created successfully.",
    )


@router.post(
    "/signup",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_auth)],
    summary="Register a new user account via Supabase Auth",
)
def signup(
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
    service: AuthService = Depends(get_auth_service),
    supabase_client: SupabaseAuthClient = Depends(get_supabase_auth_client),
):
    return _handle_signup(payload, response, db, service, supabase_client)


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_auth)],
    summary="Register a new user account (alias for /signup)",
)
def register(
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
    service: AuthService = Depends(get_auth_service),
    supabase_client: SupabaseAuthClient = Depends(get_supabase_auth_client),
):
    return _handle_signup(payload, response, db, service, supabase_client)


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit_auth)],
    summary="Authenticate user via Supabase Auth and issue HttpOnly session cookie",
)
def login(
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
    service: AuthService = Depends(get_auth_service),
    supabase_client: SupabaseAuthClient = Depends(get_supabase_auth_client),
):
    if settings.AUTH_PROVIDER.lower() == "supabase":
        user, session = service.login_supabase(db, payload, supabase_client)
        if session.access_token:
            _set_auth_cookie(response, session.access_token, session.expires_in)
        return AuthResponse(
            user=UserResponse.model_validate(user),
            expires_in_minutes=max(1, session.expires_in // 60),
            email_confirmation_required=False,
            message="Signed in successfully.",
        )

    user = service.authenticate(db, payload)
    token, _ = create_access_token(user.id, user.email)
    _set_auth_cookie(response, token, settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    return AuthResponse(
        user=UserResponse.model_validate(user),
        expires_in_minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES,
        email_confirmation_required=False,
        message="Signed in successfully.",
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke current access token and clear session cookie",
)
def logout(
    request: Request,
    response: Response,
    supabase_client: SupabaseAuthClient = Depends(get_supabase_auth_client),
):
    raw_token = extract_raw_token(request)
    if raw_token:
        if settings.AUTH_PROVIDER.lower() == "supabase":
            supabase_client.logout(raw_token)
            try:
                claims = decode_supabase_jwt(raw_token)
                exp_ts = claims.get("exp")
                expires_at = (
                    datetime.fromtimestamp(exp_ts, tz=timezone.utc)
                    if exp_ts
                    else datetime.now(timezone.utc) + timedelta(hours=1)
                )
                token_blocklist.revoke(token_revocation_key(raw_token, claims), expires_at)
            except TokenError:
                pass
        else:
            try:
                claims = decode_access_token(raw_token)
                exp_ts = claims.get("exp")
                expires_at = (
                    datetime.fromtimestamp(exp_ts, tz=timezone.utc)
                    if exp_ts
                    else datetime.now(timezone.utc)
                )
                token_blocklist.revoke(claims["jti"], expires_at)
            except TokenError:
                pass

    response.delete_cookie(
        key=settings.AUTH_COOKIE_NAME,
        httponly=True,
        secure=settings.AUTH_COOKIE_SECURE,
        samesite=settings.AUTH_COOKIE_SAMESITE,
        path="/",
    )
    return LogoutResponse(logged_out=True, message="Signed out successfully.")


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get the currently authenticated user profile",
)
def get_me(current_user: User = Depends(get_current_user)):
    return UserResponse.model_validate(current_user)


@router.post(
    "/change-password",
    response_model=LogoutResponse,
    dependencies=[Depends(rate_limit_auth)],
    summary="Change password for the currently authenticated user",
)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
    supabase_client: SupabaseAuthClient = Depends(get_supabase_auth_client),
):
    if settings.AUTH_PROVIDER.lower() == "supabase":
        raw_token = extract_raw_token(request) or ""
        # Verify current password before updating password in Supabase Auth
        supabase_client.login(current_user.email, payload.current_password)
        supabase_client.update_password(raw_token, payload.new_password)
        return LogoutResponse(logged_out=False, message="Password updated successfully.")

    service.change_password(db, current_user, payload)
    return LogoutResponse(logged_out=False, message="Password updated successfully.")
