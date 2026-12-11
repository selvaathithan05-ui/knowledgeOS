from collections import defaultdict, deque
from threading import Lock
import time

from fastapi import HTTPException, Request, status

from app.core.config import settings


class RateLimiter:
    """Thread-safe sliding-window in-memory rate limiter keyed by client IP and bucket."""

    def __init__(self, max_requests: int, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Please try again shortly.",
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)


auth_rate_limiter = RateLimiter(max_requests=settings.RATE_LIMIT_AUTH_PER_MINUTE)
ai_rate_limiter = RateLimiter(max_requests=settings.RATE_LIMIT_AI_PER_MINUTE)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit_auth(request: Request) -> None:
    auth_rate_limiter.check(f"auth:{_client_ip(request)}")


def rate_limit_ai(request: Request) -> None:
    ai_rate_limiter.check(f"ai:{_client_ip(request)}")
