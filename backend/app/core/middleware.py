import uuid
from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import settings
from app.core.logging import request_id_ctx
from app.schemas.common import ErrorResponse

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _normalize_exact_origin(raw_value: str, *, allow_path: bool = False) -> str | None:
    """Return lowercase scheme://host[:port] for exact http/https origins, else None."""
    cleaned = raw_value.strip()
    if not cleaned or "*" in cleaned:
        return None
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if scheme not in {"http", "https"} or not netloc:
        return None
    if not allow_path and (parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        return None
    return f"{scheme}://{netloc}"


def _extract_request_origin(request: Request) -> str | None:
    """Extract normalized Origin header, falling back to Referer only when Origin is absent."""
    origin_header = request.headers.get("Origin")
    if origin_header is not None and origin_header.strip():
        return _normalize_exact_origin(origin_header, allow_path=False)

    referer_header = request.headers.get("Referer")
    if referer_header is not None and referer_header.strip():
        return _normalize_exact_origin(referer_header, allow_path=True)

    return None


def _get_allowed_origins() -> set[str]:
    allowed: set[str] = set()
    for configured in settings.CORS_ORIGINS:
        normalized = _normalize_exact_origin(configured, allow_path=False)
        if normalized:
            allowed.add(normalized)
    return allowed


def _apply_security_headers(response: Response, req_id: str) -> None:
    response.headers["X-Request-ID"] = req_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if settings.ENVIRONMENT.lower() == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"


class SecurityAndCorrelationMiddleware(BaseHTTPMiddleware):
    """Enforce production CSRF Origin/Referer checks and attach security/correlation headers."""

    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_ctx.set(req_id)
        try:
            if (
                settings.ENVIRONMENT.lower() == "production"
                and request.method.upper() in _UNSAFE_METHODS
                and bool(request.cookies.get(settings.AUTH_COOKIE_NAME))
            ):
                req_origin = _extract_request_origin(request)
                if not req_origin or req_origin not in _get_allowed_origins():
                    payload = ErrorResponse(
                        error_code="CSRF_FORBIDDEN",
                        message="Cross-site request blocked: untrusted or missing request origin.",
                    )
                    response = JSONResponse(status_code=403, content=payload.model_dump())
                    _apply_security_headers(response, req_id)
                    return response

            response = await call_next(request)
        finally:
            request_id_ctx.reset(token)

        _apply_security_headers(response, req_id)
        return response
