import math
from typing import Protocol, runtime_checkable

from app.core.config import settings
from app.core.http_client import post_json_with_retry
from app.core.logging import get_logger

logger = get_logger(__name__)

TASK_RETRIEVAL_DOCUMENT = "RETRIEVAL_DOCUMENT"
TASK_RETRIEVAL_QUERY = "RETRIEVAL_QUERY"


class EmbeddingError(Exception):
    """Raised when an embedding provider fails or is misconfigured."""


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Protocol for configurable embedding API providers."""

    model_name: str
    dimension: int

    def embed_text(self, text: str, task_type: str | None = None) -> list[float]:
        """Generate an embedding vector for a single text string."""
        ...

    def embed_texts(self, texts: list[str], task_type: str | None = None) -> list[list[float]]:
        """Generate embedding vectors for a list of text strings."""
        ...


def _post_with_retry(
    url: str,
    headers: dict[str, str],
    json_payload: dict,
    max_retries: int | None = None,
    timeout: float | None = None,
) -> dict:
    """Execute an HTTP POST with exponential backoff on rate limits (429) and 5xx errors."""
    return post_json_with_retry(
        url=url,
        headers=headers,
        json_payload=json_payload,
        max_retries=max_retries if max_retries is not None else settings.EMBEDDING_MAX_RETRIES,
        timeout=timeout if timeout is not None else settings.EMBEDDING_TIMEOUT,
        error_factory=EmbeddingError,
        service_label="Embedding provider",
    )


def _validate_vectors(
    texts: list[str],
    vectors: list[list[float]],
    expected_dimension: int,
) -> list[list[float]]:
    """Validate returned vector count, exact dimensionality, and finite numeric values."""
    if len(vectors) != len(texts):
        raise EmbeddingError(
            f"Embedding count mismatch: expected {len(texts)}, got {len(vectors)}."
        )
    for idx, vec in enumerate(vectors):
        if not isinstance(vec, list) or len(vec) != expected_dimension:
            actual = len(vec) if isinstance(vec, list) else type(vec).__name__
            raise EmbeddingError(
                f"Vector dimension mismatch at index {idx}: expected {expected_dimension}, got {actual}."
            )
        if not all(isinstance(v, (int, float)) and math.isfinite(float(v)) for v in vec):
            raise EmbeddingError(f"Non-finite embedding value returned at index {idx}.")
    return vectors


class OpenAIEmbeddingProvider:
    """OpenAI Embeddings API provider (e.g., text-embedding-3-small, 1536 dims)."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        dimension: int | None = None,
    ) -> None:
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.model_name = model_name or settings.EMBEDDING_MODEL
        self.dimension = dimension or settings.EMBEDDING_DIMENSION
        if not self.api_key:
            raise EmbeddingError("OPENAI_API_KEY is not configured.")

    def embed_text(self, text: str, task_type: str | None = None) -> list[float]:
        if not text or not text.strip():
            raise EmbeddingError("Cannot generate embedding for empty text.")
        return self.embed_texts([text], task_type=task_type)[0]

    def embed_texts(self, texts: list[str], task_type: str | None = None) -> list[list[float]]:
        if not texts:
            return []
        if any(not t or not t.strip() for t in texts):
            raise EmbeddingError("Cannot generate embeddings for empty text.")
        data = _post_with_retry(
            url="https://api.openai.com/v1/embeddings",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json_payload={"model": self.model_name, "input": texts},
        )
        items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
        vectors = [item["embedding"] for item in items]
        return _validate_vectors(texts, vectors, self.dimension)


class GeminiEmbeddingProvider:
    """Google Gemini Developer API embeddings provider (gemini-embedding-001, 1536 dims)."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        dimension: int | None = None,
    ) -> None:
        self.api_key = api_key or settings.GOOGLE_API_KEY
        self.model_name = model_name or settings.EMBEDDING_MODEL
        self.dimension = dimension or settings.EMBEDDING_DIMENSION
        if not self.api_key:
            raise EmbeddingError("GOOGLE_API_KEY is not configured.")

    def embed_text(
        self,
        text: str,
        task_type: str | None = TASK_RETRIEVAL_QUERY,
    ) -> list[float]:
        if not text or not text.strip():
            raise EmbeddingError("Cannot generate embedding for empty text.")
        resolved_task = task_type or TASK_RETRIEVAL_QUERY
        return self.embed_texts([text], task_type=resolved_task)[0]

    def embed_texts(
        self,
        texts: list[str],
        task_type: str | None = TASK_RETRIEVAL_DOCUMENT,
    ) -> list[list[float]]:
        if not texts:
            return []
        if any(not t or not t.strip() for t in texts):
            raise EmbeddingError("Cannot generate embeddings for empty text.")

        resolved_task = task_type or TASK_RETRIEVAL_DOCUMENT
        model_path = (
            self.model_name
            if self.model_name.startswith("models/")
            else f"models/{self.model_name}"
        )
        requests_payload = [
            {
                "model": model_path,
                "content": {"parts": [{"text": text}]},
                "taskType": resolved_task,
                "outputDimensionality": self.dimension,
            }
            for text in texts
        ]
        data = _post_with_retry(
            url=f"https://generativelanguage.googleapis.com/v1beta/{model_path}:batchEmbedContents",
            headers={
                "x-goog-api-key": self.api_key,
                "Content-Type": "application/json",
            },
            json_payload={"requests": requests_payload},
        )
        vectors = [item["values"] for item in data.get("embeddings", [])]
        return _validate_vectors(texts, vectors, self.dimension)


def get_embedding_provider(provider_name: str | None = None) -> EmbeddingProvider:
    """Factory returning the configured EmbeddingProvider instance."""
    name = (provider_name or settings.EMBEDDING_PROVIDER).lower().strip()
    if name == "openai":
        return OpenAIEmbeddingProvider()
    if name == "gemini":
        return GeminiEmbeddingProvider()
    raise EmbeddingError(f"Unsupported embedding provider '{name}'. Use 'gemini' or 'openai'.")
