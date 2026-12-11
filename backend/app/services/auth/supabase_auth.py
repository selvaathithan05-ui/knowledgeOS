from dataclasses import dataclass
from functools import lru_cache
import hashlib
import uuid

from fastapi import HTTPException, status
import httpx
import jwt
from jwt import PyJWKClient

from app.core.config import settings
from app.core.logging import get_logger
from app.services.auth.security import TokenError, token_blocklist

logger = get_logger(__name__)


def token_revocation_key(token: str, claims: dict | None = None) -> str:
    """Compute a stable revocation key using jti when present, else SHA-256 of the raw token."""
    if claims and claims.get("jti"):
        return str(claims["jti"])
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@lru_cache(maxsize=4)
def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True)


def decode_supabase_jwt(token: str) -> dict:
    """Verify a Supabase-issued JWT using JWKS (ES256/RS256) or SUPABASE_JWT_SECRET (HS256)."""
    if not settings.SUPABASE_URL:
        raise TokenError("SUPABASE_URL is not configured for JWT verification.")

    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise TokenError("Invalid authentication token header.") from exc

    alg = header.get("alg", "ES256")
    issuer = f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1"

    try:
        if alg == "HS256":
            if not settings.SUPABASE_JWT_SECRET:
                raise TokenError("SUPABASE_JWT_SECRET is required to verify HS256 tokens.")
            signing_key = settings.SUPABASE_JWT_SECRET
            algorithms = ["HS256"]
        else:
            jwks_url = settings.SUPABASE_JWKS_URL or f"{issuer}/.well-known/jwks.json"
            jwk_client = _get_jwk_client(jwks_url)
            signing_key = jwk_client.get_signing_key_from_jwt(token).key
            algorithms = [alg]

        payload = jwt.decode(
            token,
            signing_key,
            algorithms=algorithms,
            audience="authenticated",
            issuer=issuer,
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Authentication token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("Invalid authentication token.") from exc
    except Exception as exc:
        logger.warning("Supabase JWKS verification error: %s", exc.__class__.__name__)
        raise TokenError("Failed to verify authentication token.") from exc

    if not payload.get("sub"):
        raise TokenError("Malformed authentication token: missing subject.")

    rev_key = token_revocation_key(token, payload)
    if token_blocklist.is_revoked(rev_key):
        raise TokenError("Authentication token has been revoked.")

    return payload


@dataclass(frozen=True)
class SupabaseAuthSession:
    """Normalized result returned from Supabase Auth GoTrue REST endpoints."""

    user_id: uuid.UUID
    email: str
    full_name: str
    access_token: str | None
    expires_in: int
    email_confirmation_required: bool = False


class SupabaseAuthClient:
    """Thin HTTP client for Supabase Auth (GoTrue) REST API."""

    def __init__(
        self,
        supabase_url: str | None = None,
        anon_key: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.supabase_url = (supabase_url or settings.SUPABASE_URL or "").rstrip("/")
        self.anon_key = anon_key or settings.SUPABASE_ANON_KEY or ""
        self.timeout = timeout

    def _require_configured(self) -> None:
        if not self.supabase_url or not self.anon_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Supabase Auth is not configured (SUPABASE_URL / SUPABASE_ANON_KEY missing).",
            )

    def _headers(self, access_token: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.anon_key,
            "Content-Type": "application/json",
        }
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        return headers

    def signup(self, email: str, password: str, full_name: str) -> SupabaseAuthSession:
        self._require_configured()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{self.supabase_url}/auth/v1/signup",
                    headers=self._headers(),
                    json={
                        "email": email,
                        "password": password,
                        "data": {"full_name": full_name},
                    },
                )
        except httpx.RequestError as exc:
            logger.warning("Supabase signup network error: %s", exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Authentication service is temporarily unreachable.",
            ) from exc

        data = resp.json() if resp.content else {}
        if resp.status_code >= 400:
            msg = str(data.get("msg") or data.get("error_description") or data.get("message") or "Registration failed.")
            lower = msg.lower()
            if "already registered" in lower or "already exists" in lower or resp.status_code == 409:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with this email already exists.",
                )
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

        user_obj = data.get("user") or data
        user_id_raw = user_obj.get("id")
        if not user_id_raw:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unexpected response from authentication provider.",
            )

        access_token = data.get("access_token")
        # Supabase obfuscates duplicate email signup when email confirmation is on by returning empty identities
        identities = user_obj.get("identities")
        if isinstance(identities, list) and len(identities) == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        return SupabaseAuthSession(
            user_id=uuid.UUID(str(user_id_raw)),
            email=str(user_obj.get("email") or email).lower(),
            full_name=str((user_obj.get("user_metadata") or {}).get("full_name") or full_name),
            access_token=access_token,
            expires_in=int(data.get("expires_in") or 3600),
            email_confirmation_required=access_token is None,
        )

    def login(self, email: str, password: str) -> SupabaseAuthSession:
        self._require_configured()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{self.supabase_url}/auth/v1/token?grant_type=password",
                    headers=self._headers(),
                    json={"email": email, "password": password},
                )
        except httpx.RequestError as exc:
            logger.warning("Supabase login network error: %s", exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Authentication service is temporarily unreachable.",
            ) from exc

        data = resp.json() if resp.content else {}
        if resp.status_code >= 400:
            msg = str(data.get("error_description") or data.get("msg") or "Invalid email or password.")
            logger.warning("Failed Supabase login attempt for email=%s", email)
            if "not confirmed" in msg.lower():
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Please confirm your email address before signing in.",
                )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )

        user_obj = data.get("user") or {}
        access_token = data.get("access_token")
        user_id_raw = user_obj.get("id")
        if not access_token or not user_id_raw:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Authentication provider did not return a valid session.",
            )

        meta = user_obj.get("user_metadata") or {}
        resolved_email = str(user_obj.get("email") or email).lower()
        return SupabaseAuthSession(
            user_id=uuid.UUID(str(user_id_raw)),
            email=resolved_email,
            full_name=str(meta.get("full_name") or resolved_email.split("@")[0]),
            access_token=access_token,
            expires_in=int(data.get("expires_in") or 3600),
            email_confirmation_required=False,
        )

    def logout(self, access_token: str) -> None:
        if not self.supabase_url or not self.anon_key or not access_token:
            return
        try:
            with httpx.Client(timeout=self.timeout) as client:
                client.post(
                    f"{self.supabase_url}/auth/v1/logout",
                    headers=self._headers(access_token=access_token),
                )
        except httpx.RequestError as exc:
            logger.warning("Supabase logout request failed: %s", exc.__class__.__name__)

    def update_password(self, access_token: str, new_password: str) -> None:
        self._require_configured()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.put(
                    f"{self.supabase_url}/auth/v1/user",
                    headers=self._headers(access_token=access_token),
                    json={"password": new_password},
                )
        except httpx.RequestError as exc:
            logger.warning("Supabase password update network error: %s", exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Authentication service is temporarily unreachable.",
            ) from exc

        if resp.status_code >= 400:
            data = resp.json() if resp.content else {}
            msg = str(data.get("msg") or data.get("message") or "Failed to update password.")
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
