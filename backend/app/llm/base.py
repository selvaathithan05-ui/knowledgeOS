from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class LLMError(Exception):
    """Raised when an external LLM provider fails, times out, or is misconfigured."""


@dataclass(frozen=True)
class LLMResponse:
    """Normalized response returned by an LLMProvider."""

    content: str
    provider: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@runtime_checkable
class LLMProvider(Protocol):
    """Protocol for configurable external LLM providers."""

    provider_name: str
    model_name: str

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        """Generate a text completion from system and user prompts."""
        ...

    async def agenerate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        """Async-compatible text completion from system and user prompts."""
        ...
