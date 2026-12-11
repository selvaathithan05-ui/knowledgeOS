from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.llm.base import LLMError
from app.llm.providers.api_provider import GeminiLLMProvider, OpenAILLMProvider
from app.rag.answer_generator import AnswerGenerator


def test_openai_llm_provider_success():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [{"message": {"content": "Grounded answer [1]."}}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
    }
    with patch("app.core.http_client.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.post.return_value = mock_resp
        provider = OpenAILLMProvider(api_key="test-key", model_name="gpt-4o-mini")
        res = provider.generate("sys", "usr")
        assert res.content == "Grounded answer [1]."
        assert res.total_tokens == 60


def test_gemini_llm_provider_success():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "Gemini grounded answer [1]."}]}}],
        "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 12, "totalTokenCount": 52},
    }
    with patch("app.core.http_client.httpx.Client") as mock_client:
        mock_client.return_value.__enter__.return_value.post.return_value = mock_resp
        provider = GeminiLLMProvider(api_key="test-key", model_name="gemini-2.0-flash")
        res = provider.generate("sys", "usr")
        assert res.content == "Gemini grounded answer [1]."
        assert res.total_tokens == 52


def test_llm_provider_retries_on_429_and_handles_empty():
    mock_resp = MagicMock()
    mock_resp.status_code = 429
    with (
        patch("app.core.http_client.httpx.Client") as mock_client,
        patch("app.core.http_client.time.sleep") as mock_sleep,
    ):
        mock_client.return_value.__enter__.return_value.post.return_value = mock_resp
        provider = OpenAILLMProvider(api_key="test-key", max_retries=1)
        with pytest.raises(LLMError, match="failed after"):
            provider.generate("sys", "usr")
        assert mock_sleep.call_count == 1

    mock_provider = MagicMock()
    mock_provider.generate.return_value = MagicMock(content="   ")
    generator = AnswerGenerator(provider=mock_provider)
    with pytest.raises(HTTPException) as exc_info:
        generator.generate_answer("sys", "usr", 0.1, 256)
    assert exc_info.value.status_code == 502
