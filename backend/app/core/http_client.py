import time
from typing import Callable

import httpx

from app.core.logging import get_logger

logger = get_logger(__name__)


def post_json_with_retry(
    url: str,
    headers: dict[str, str],
    json_payload: dict,
    max_retries: int,
    timeout: float,
    error_factory: Callable[[str], Exception],
    service_label: str = "API",
) -> dict:
    """Execute an HTTP POST with exponential backoff on 429/5xx and network errors."""
    last_error = "Unknown provider error"
    for attempt in range(max_retries + 1):
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(url, headers=headers, json=json_payload)

            if response.status_code == 200:
                return response.json()

            if response.status_code in (429, 500, 502, 503, 504):
                last_error = f"Provider returned HTTP {response.status_code}"
                if attempt < max_retries:
                    delay = min(2**attempt, 8)
                    logger.warning(
                        "%s transient error (%s), retrying in %ss...",
                        service_label,
                        response.status_code,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                raise error_factory(
                    f"{service_label} failed after {max_retries + 1} attempts: {last_error}"
                )

            raise error_factory(
                f"{service_label} rejected request with HTTP {response.status_code}."
            )

        except httpx.RequestError as exc:
            last_error = exc.__class__.__name__
            if attempt < max_retries:
                delay = min(2**attempt, 8)
                logger.warning(
                    "%s network error (%s), retrying in %ss...",
                    service_label,
                    last_error,
                    delay,
                )
                time.sleep(delay)
                continue
            raise error_factory(f"{service_label} network failure: {last_error}") from exc

    raise error_factory(last_error)
