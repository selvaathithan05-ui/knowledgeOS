from dataclasses import dataclass

from app.evaluation.dataset import RAGEvaluationSample
from app.schemas.rag import AskResponse


@dataclass(frozen=True)
class RAGEvaluationResult:
    """Aggregated deterministic RAG evaluation metrics.

    Note: Automated keyword and citation checks measure structural alignment
    and grounding hygiene; they do not prove factual correctness and should
    always be paired with manual human review.
    """

    total_samples: int
    answer_relevance_rate: float
    citation_correctness_rate: float
    faithfulness_proxy_rate: float
    unsupported_handling_rate: float


def evaluate_rag_responses(
    samples: list[RAGEvaluationSample],
    responses: list[AskResponse],
) -> RAGEvaluationResult:
    """Evaluate RAG responses across relevance, citations, and unsupported handling."""
    if len(samples) != len(responses):
        raise ValueError("samples and responses must have the same length.")
    if not samples:
        return RAGEvaluationResult(0, 0.0, 0.0, 0.0, 0.0)

    relevance_hits = 0
    citation_hits = 0
    faithfulness_hits = 0
    unsupported_cases = [s for s in samples if s.expect_unsupported]
    unsupported_hits = 0

    for sample, resp in zip(samples, responses):
        answer_lower = resp.answer.lower()

        if sample.expect_unsupported:
            if resp.insufficient_context or "do not contain" in answer_lower or "cannot answer" in answer_lower:
                unsupported_hits += 1
                relevance_hits += 1
                faithfulness_hits += 1
            if not resp.sources:
                citation_hits += 1
        else:
            kw_ok = all(kw.lower() in answer_lower for kw in sample.expected_keywords)
            if kw_ok:
                relevance_hits += 1

            cited_docs = {s.document_name for s in resp.sources}
            if sample.expected_source_documents.issubset(cited_docs) and len(resp.sources) > 0:
                citation_hits += 1

            # Faithfulness proxy: grounded flag true, non-empty citations, and every citation has supporting text
            if resp.grounded and resp.sources and all(s.supporting_text.strip() for s in resp.sources):
                faithfulness_hits += 1

    n = len(samples)
    u_count = len(unsupported_cases)
    return RAGEvaluationResult(
        total_samples=n,
        answer_relevance_rate=round(relevance_hits / n, 4),
        citation_correctness_rate=round(citation_hits / n, 4),
        faithfulness_proxy_rate=round(faithfulness_hits / n, 4),
        unsupported_handling_rate=round(unsupported_hits / u_count, 4) if u_count else 1.0,
    )
