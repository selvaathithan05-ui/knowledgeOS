from dataclasses import dataclass


@dataclass(frozen=True)
class EvaluationSample:
    """A single retrieval evaluation query with expected relevant chunk IDs."""

    query: str
    relevant_chunk_ids: set[str]


@dataclass(frozen=True)
class EvaluationReport:
    """Aggregated retrieval quality metrics across an evaluation dataset."""

    k: int
    total_queries: int
    mean_precision_at_k: float
    mean_recall_at_k: float
    retrieval_success_rate: float


def precision_at_k(retrieved_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """Fraction of top-K retrieved chunks that are relevant."""
    if k <= 0:
        raise ValueError("k must be positive.")
    top_k = retrieved_ids[:k]
    if not top_k:
        return 0.0
    hits = sum(1 for cid in top_k if cid in relevant_ids)
    return hits / len(top_k)


def recall_at_k(retrieved_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """Fraction of all relevant chunks that appear in the top-K retrieved results."""
    if k <= 0:
        raise ValueError("k must be positive.")
    if not relevant_ids:
        return 0.0
    top_k = retrieved_ids[:k]
    hits = sum(1 for cid in top_k if cid in relevant_ids)
    return hits / len(relevant_ids)


def evaluate_retrieval(
    samples: list[EvaluationSample],
    retrieved_per_query: list[list[str]],
    k: int = 5,
) -> EvaluationReport:
    """Compute mean Precision@K, mean Recall@K, and Retrieval Success Rate."""
    if len(samples) != len(retrieved_per_query):
        raise ValueError("samples and retrieved_per_query must have the same length.")
    if not samples:
        return EvaluationReport(
            k=k,
            total_queries=0,
            mean_precision_at_k=0.0,
            mean_recall_at_k=0.0,
            retrieval_success_rate=0.0,
        )

    precisions = [
        precision_at_k(ret, sample.relevant_chunk_ids, k)
        for sample, ret in zip(samples, retrieved_per_query)
    ]
    recalls = [
        recall_at_k(ret, sample.relevant_chunk_ids, k)
        for sample, ret in zip(samples, retrieved_per_query)
    ]
    successes = [
        1.0 if any(cid in sample.relevant_chunk_ids for cid in ret[:k]) else 0.0
        for sample, ret in zip(samples, retrieved_per_query)
    ]

    n = len(samples)
    return EvaluationReport(
        k=k,
        total_queries=n,
        mean_precision_at_k=round(sum(precisions) / n, 4),
        mean_recall_at_k=round(sum(recalls) / n, 4),
        retrieval_success_rate=round(sum(successes) / n, 4),
    )
