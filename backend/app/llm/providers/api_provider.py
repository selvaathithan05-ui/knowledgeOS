import anyio

from app.core.config import settings
from app.core.http_client import post_json_with_retry
from app.llm.base import LLMError, LLMProvider, LLMResponse


class OpenAILLMProvider:
    """OpenAI Chat Completions API provider."""

    provider_name = "openai"

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.model_name = model_name or settings.LLM_MODEL
        self.timeout = timeout if timeout is not None else settings.LLM_TIMEOUT
        self.max_retries = max_retries if max_retries is not None else settings.LLM_MAX_RETRIES
        if not self.api_key:
            raise LLMError("OPENAI_API_KEY is not configured.")

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        data = post_json_with_retry(
            url="https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json_payload={
                "model": self.model_name,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
            max_retries=self.max_retries,
            timeout=self.timeout,
            error_factory=LLMError,
            service_label="OpenAI LLM provider",
        )

        if not isinstance(data, dict):
            raise LLMError("OpenAI provider returned a malformed response payload.")
        choices = data.get("choices") or []
        if not choices or not isinstance(choices, list):
            raise LLMError("LLM provider returned no completion choices.")
        content = (choices[0].get("message") or {}).get("content") or ""
        if not isinstance(content, str) or not content.strip():
            raise LLMError("LLM provider returned an empty response.")

        usage = data.get("usage") or {}
        return LLMResponse(
            content=content.strip(),
            provider=self.provider_name,
            model=self.model_name,
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            total_tokens=usage.get("total_tokens"),
        )

    async def agenerate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        return await anyio.to_thread.run_sync(
            lambda: self.generate(system_prompt, user_prompt, temperature, max_tokens)
        )


class GeminiLLMProvider:
    """Google Gemini GenerateContent API provider (default: gemini-3.5-flash-lite)."""

    provider_name = "gemini"

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self.api_key = api_key or settings.GOOGLE_API_KEY
        self.model_name = model_name or settings.LLM_MODEL
        self.timeout = timeout if timeout is not None else settings.LLM_TIMEOUT
        self.max_retries = max_retries if max_retries is not None else settings.LLM_MAX_RETRIES
        if not self.api_key:
            raise LLMError("GOOGLE_API_KEY is not configured.")

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        model_id = self.model_name.removeprefix("models/")
        data = post_json_with_retry(
            url=f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent",
            headers={
                "x-goog-api-key": self.api_key,
                "Content-Type": "application/json",
            },
            json_payload={
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": max_tokens,
                },
            },
            max_retries=self.max_retries,
            timeout=self.timeout,
            error_factory=LLMError,
            service_label="Gemini LLM provider",
        )

        if not isinstance(data, dict):
            raise LLMError("Gemini provider returned a malformed response payload.")
        candidates = data.get("candidates") or []
        if not candidates or not isinstance(candidates, list):
            raise LLMError("Gemini provider returned no candidates.")
        first = candidates[0] if isinstance(candidates[0], dict) else {}
        parts = ((first.get("content") or {}).get("parts")) or []
        if not isinstance(parts, list):
            raise LLMError("Gemini provider returned malformed content parts.")
        content = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        if not content:
            finish_reason = first.get("finishReason", "UNKNOWN")
            raise LLMError(f"Gemini provider returned an empty response (finishReason={finish_reason}).")

        usage = data.get("usageMetadata") or {}
        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=model_id,
            prompt_tokens=usage.get("promptTokenCount"),
            completion_tokens=usage.get("candidatesTokenCount"),
            total_tokens=usage.get("totalTokenCount"),
        )

    async def agenerate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        return await anyio.to_thread.run_sync(
            lambda: self.generate(system_prompt, user_prompt, temperature, max_tokens)
        )


def get_llm_provider(provider_name: str | None = None) -> LLMProvider:
    """Factory returning the configured external LLMProvider."""
    name = (provider_name or settings.LLM_PROVIDER).lower().strip()
    if name == "openai":
        return OpenAILLMProvider()
    if name == "gemini":
        return GeminiLLMProvider()
    raise LLMError(f"Unsupported LLM provider '{name}'. Use 'gemini' or 'openai'.")
