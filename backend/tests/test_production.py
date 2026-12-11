import logging

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from app.core import middleware as middleware_module
from app.core.config import Settings
from app.core.logging import RequestIdFilter, request_id_ctx
from app.core.middleware import SecurityAndCorrelationMiddleware
from app.core.rate_limiter import RateLimiter


def _run_coro_sync(coro):
    """Drive an async coroutine that performs no OS I/O without creating an event-loop socketpair."""
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    raise RuntimeError("Coroutine yielded unexpectedly")


def test_validate_production_config_fails_on_unsafe_defaults(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    unsafe = Settings(
        ENVIRONMENT="production",
        POSTGRES_PASSWORD="knowledgeos_dev",
        AUTH_COOKIE_SECURE=False,
        CORS_ORIGINS=["*"],
    )
    with pytest.raises(ValueError, match="Invalid production configuration"):
        unsafe.validate_production_config()

    monkeypatch.setenv("JWT_SECRET_KEY", "super-strong-production-secret-key")
    safe = Settings(
        ENVIRONMENT="production",
        POSTGRES_PASSWORD="StrongProdPassword!99",
        AUTH_COOKIE_SECURE=True,
        CORS_ORIGINS=["https://app.knowledgeos.example"],
    )
    safe.validate_production_config()


def test_rate_limiter_enforces_limit_and_retry_after():
    limiter = RateLimiter(max_requests=2, window_seconds=60)
    limiter.check("client-1")
    limiter.check("client-1")
    with pytest.raises(HTTPException) as exc_info:
        limiter.check("client-1")
    assert exc_info.value.status_code == 429
    assert "Retry-After" in (exc_info.value.headers or {})
    # Different key is independent
    limiter.check("client-2")


def test_request_id_logging_filter():
    filt = RequestIdFilter()
    record = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", (), None)
    token = request_id_ctx.set("req-abc123")
    try:
        assert filt.filter(record) is True
        assert record.request_id == "req-abc123"
    finally:
        request_id_ctx.reset(token)


def test_security_and_correlation_middleware_headers():
    middleware = SecurityAndCorrelationMiddleware(app=lambda s, r, se: None)
    req = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/ping",
            "headers": [(b"x-request-id", b"trace-xyz")],
        }
    )

    async def call_next(_request: Request) -> Response:
        assert request_id_ctx.get() == "trace-xyz"
        return Response("ok", status_code=200)

    res = _run_coro_sync(middleware.dispatch(req, call_next))
    assert res.status_code == 200
    assert res.headers["X-Request-ID"] == "trace-xyz"
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert res.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert request_id_ctx.get() == "-"


def _build_request(method: str, headers: list[tuple[bytes, bytes]]) -> Request:
    return Request(
        {
            "type": "http",
            "method": method,
            "path": "/api/v1/documents/upload",
            "headers": headers,
        }
    )


def test_csrf_allows_exact_origin_and_referer_fallback_in_production(monkeypatch):
    monkeypatch.setattr(middleware_module.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(
        middleware_module.settings,
        "CORS_ORIGINS",
        ["https://knowledgeos-pilot.vercel.app"],
    )
    mw = SecurityAndCorrelationMiddleware(app=lambda s, r, se: None)
    cookie_header = (b"cookie", b"knowledgeos_access_token=jwt-token-value")

    async def ok_next(_request: Request) -> Response:
        return Response("ok", status_code=200)

    # Exact Origin allowed across unsafe methods
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        req = _build_request(
            method,
            [cookie_header, (b"origin", b"https://knowledgeos-pilot.vercel.app")],
        )
        res = _run_coro_sync(mw.dispatch(req, ok_next))
        assert res.status_code == 200
        assert res.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"

    # Absent Origin -> valid Referer origin allowed
    req_ref = _build_request(
        "POST",
        [
            cookie_header,
            (b"referer", b"https://knowledgeos-pilot.vercel.app/documents?tab=upload"),
        ],
    )
    res_ref = _run_coro_sync(mw.dispatch(req_ref, ok_next))
    assert res_ref.status_code == 200

    # Safe methods allowed even without Origin/Referer
    for safe_method in ("GET", "HEAD", "OPTIONS"):
        req_safe = _build_request(safe_method, [cookie_header])
        res_safe = _run_coro_sync(mw.dispatch(req_safe, ok_next))
        assert res_safe.status_code == 200


def test_csrf_rejects_missing_untrusted_wildcard_and_subdomain_origins(monkeypatch):
    monkeypatch.setattr(middleware_module.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(
        middleware_module.settings,
        "CORS_ORIGINS",
        ["https://knowledgeos-pilot.vercel.app", "*"],
    )
    mw = SecurityAndCorrelationMiddleware(app=lambda s, r, se: None)
    cookie_header = (b"cookie", b"knowledgeos_access_token=jwt-token-value")

    async def fail_if_called(_request: Request) -> Response:
        raise AssertionError("call_next must not run on CSRF-rejected requests")

    bad_header_sets = [
        [cookie_header],  # Missing Origin and Referer
        [cookie_header, (b"origin", b"null")],  # Opaque null origin
        [cookie_header, (b"origin", b"https://evil.example.com")],  # Untrusted site
        [cookie_header, (b"origin", b"https://evil.knowledgeos-pilot.vercel.app")],  # Subdomain spoof
        [cookie_header, (b"origin", b"http://knowledgeos-pilot.vercel.app")],  # Scheme mismatch
        [cookie_header, (b"referer", b"https://evil.example.com/attack.html")],  # Untrusted Referer
        [
            cookie_header,
            (b"origin", b"https://evil.example.com"),
            (b"referer", b"https://knowledgeos-pilot.vercel.app/documents"),
        ],  # Invalid Origin must not fall back to Referer
    ]
    for headers in bad_header_sets:
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            req = _build_request(method, headers)
            res = _run_coro_sync(mw.dispatch(req, fail_if_called))
            assert res.status_code == 403
            assert b"CSRF_FORBIDDEN" in res.body
            assert res.headers["X-Content-Type-Options"] == "nosniff"
            assert request_id_ctx.get() == "-"


def test_csrf_skips_unauthenticated_and_bearer_only_requests(monkeypatch):
    monkeypatch.setattr(middleware_module.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(
        middleware_module.settings,
        "CORS_ORIGINS",
        ["https://knowledgeos-pilot.vercel.app"],
    )
    mw = SecurityAndCorrelationMiddleware(app=lambda s, r, se: None)

    async def ok_next(_request: Request) -> Response:
        return Response("ok", status_code=200)

    # Login / signup without auth cookie and without Origin must not be blocked
    req_login = _build_request("POST", [])
    assert _run_coro_sync(mw.dispatch(req_login, ok_next)).status_code == 200

    # Bearer-only non-cookie API request without Origin must not be blocked
    req_bearer = _build_request("POST", [(b"authorization", b"Bearer api-token")])
    assert _run_coro_sync(mw.dispatch(req_bearer, ok_next)).status_code == 200
