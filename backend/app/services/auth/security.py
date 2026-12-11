from datetime import datetime, timedelta, timezone
from threading import Lock
import uuid

import bcrypt
import jwt

from app.core.config import settings


class TokenError(Exception):
    """Raised when a JWT token is invalid, expired, or revoked."""


class TokenBlocklist:
    """Thread-safe in-memory store for invalidated JWT IDs (jti) on logout."""

    def __init__(self) -> None:
        self._revoked: dict[str, datetime] = {}
        self._lock = Lock()

    def revoke(self, jti: str, expires_at: datetime) -> None:
        with self._lock:
            now = datetime.now(timezone.utc)
            self._revoked = {k: v for k, v in self._revoked.items() if v > now}
            self._revoked[jti] = expires_at

    def is_revoked(self, jti: str) -> bool:
        with self._lock:
            exp = self._revoked.get(jti)
            if not exp:
                return False
            if exp <= datetime.now(timezone.utc):
                self._revoked.pop(jti, None)
                return False
            return True


token_blocklist = TokenBlocklist()


def hash_password(plain_password: str) -> str:
    """Hash a plain-text password using bcrypt."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except ValueError:
        return False


def create_access_token(
    user_id: uuid.UUID,
    email: str,
    expires_delta: timedelta | None = None,
) -> tuple[str, datetime]:
    """Create a signed JWT access token with unique jti and expiration."""
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload = {
        "sub": str(user_id),
        "email": email,
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": expire,
    }
    token = jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    return token, expire


def decode_access_token(token: str) -> dict:
    """Decode and validate a JWT access token, checking signature, expiry, and blocklist."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Authentication token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("Invalid authentication token.") from exc

    jti = payload.get("jti")
    sub = payload.get("sub")
    if not jti or not sub:
        raise TokenError("Malformed authentication token.")

    if token_blocklist.is_revoked(jti):
        raise TokenError("Authentication token has been revoked.")

    return payload
