from dataclasses import dataclass, replace
import re
import time

from fastapi import HTTPException, status

from app.core.logging import get_logger
from app.llm.base import LLMError, LLMProvider, LLMResponse
from app.llm.providers.api_provider import get_llm_provider

logger = get_logger(__name__)

_INSUFFICIENT_MARKER_RE = re.compile(
    r"[ \t]*\[INSUFFICIENT_EVIDENCE\][ \t]*[:\-]?[ \t]*",
    re.IGNORECASE,
)
_SAFETY_REFUSAL_RE = re.compile(
    r"\b(safety policy|safety guidelines|harmful|dangerous|illegal|unethical|cannot assist with that request|violates? (?:policy|policies)|content policy)\b",
    re.IGNORECASE,
)
_INSUFFICIENT_PHRASE_RE = re.compile(
    r"("
    r"(?:available|provided|uploaded|supplied|retrieved)\s+(?:documents?|context(?:\s+sources)?|sources?|files?|excerpts?|text)\s+do(?:es)?\s+not\s+(?:contain|include|have|provide|mention)(?:\s+(?:sufficient|enough|relevant|any))?"
    r"|do(?:es)?\s+not\s+contain\s+(?:sufficient|enough)\s+(?:relevant\s+)?(?:information|evidence|context|details)\s+(?:to\s+answer|about|regarding)"
    r"|cannot\s+(?:answer|be\s+answered|determine)\s+(?:this\s+question\s+)?(?:because|from|based\s+on)\s+the\s+(?:available|provided|uploaded|supplied)"
    r"|(?:there\s+is|i\s+have)\s+insufficient\s+(?:relevant\s+)?(?:information|evidence|context)\s+(?:in\s+the\s+(?:available|provided|uploaded)|to\s+answer)"
    r"|no\s+relevant\s+(?:information|evidence|context)\s+(?:was\s+)?(?:found|is\s+available)\s+in\s+the\s+(?:available|provided|uploaded)"
    r")",
    re.IGNORECASE,
)

DEFAULT_INSUFFICIENT_EVIDENCE_TEXT = (
    "I cannot answer this question because the uploaded documents do not contain "
    "sufficient relevant information."
)


@dataclass(frozen=True)
class GeneratedAnswer:
    """Validated LLM generation output with timing and explicit evidence-sufficiency status."""

    response: LLMResponse
    generation_time_ms: float
    insufficient_evidence: bool = False


def parse_generated_answer(llm_response: LLMResponse) -> tuple[LLMResponse, bool]:
    """Parse structured [INSUFFICIENT_EVIDENCE] marker anywhere in response or scoped insufficiency phrasing.

    Distinguishes evidence insufficiency from safety refusals and normal factual answers
    (even when factual answers happen to use words like 'insufficient' in domain text,
    and even when an insufficiency refusal includes stray citation tags like [1]).
    """
    raw = llm_response.content.strip()
    if _INSUFFICIENT_MARKER_RE.search(raw):
        cleaned = _INSUFFICIENT_MARKER_RE.sub(" ", raw)
        cleaned = "\n".join(line.strip() for line in cleaned.splitlines())
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        cleaned = re.sub(r" {2,}", " ", cleaned).strip()
        if not cleaned:
            cleaned = DEFAULT_INSUFFICIENT_EVIDENCE_TEXT
        return replace(llm_response, content=cleaned), True

    if not _SAFETY_REFUSAL_RE.search(raw) and _INSUFFICIENT_PHRASE_RE.search(raw):
        return llm_response, True

    return llm_response, False


class AnswerGenerator:
    """Generates and validates grounded answers from an external LLMProvider."""

    def __init__(self, provider: LLMProvider | None = None) -> None:
        self._provider = provider

    def _get_provider(self) -> LLMProvider:
        return self._provider or get_llm_provider()

    def generate_answer(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> GeneratedAnswer:
        start = time.perf_counter()
        try:
            provider = self._get_provider()
            llm_response = provider.generate(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except LLMError as exc:
            logger.warning("LLM generation failed: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc
        except Exception as exc:
            logger.exception("Unexpected LLM generation error")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Answer generation failed due to an external provider error.",
            ) from exc

        if not llm_response.content or not llm_response.content.strip():
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="LLM provider returned an empty answer.",
            )

        normalized_response, insufficient_evidence = parse_generated_answer(llm_response)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return GeneratedAnswer(
            response=normalized_response,
            generation_time_ms=elapsed_ms,
            insufficient_evidence=insufficient_evidence,
        )
