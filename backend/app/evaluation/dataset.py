from app.evaluation.metrics import EvaluationSample

SAMPLE_EVAL_DATASET: list[EvaluationSample] = [
    EvaluationSample(
        query="How does KnowledgeOS handle PDF text extraction?",
        relevant_chunk_ids={"chunk-pdf-1", "chunk-pdf-2"},
    ),
    EvaluationSample(
        query="What vector database and distance metric are used?",
        relevant_chunk_ids={"chunk-qdrant-1"},
    ),
    EvaluationSample(
        query="How are API rate limits handled during embedding generation?",
        relevant_chunk_ids={"chunk-embed-retry-1"},
    ),
]


from dataclasses import dataclass


@dataclass(frozen=True)
class RAGEvaluationSample:
    """Evaluation sample for end-to-end RAG answer quality and citation checks."""

    question: str
    expected_answer: str
    expected_keywords: tuple[str, ...]
    expected_source_documents: set[str]
    expect_unsupported: bool = False


SAMPLE_RAG_EVAL_DATASET: list[RAGEvaluationSample] = [
    RAGEvaluationSample(
        question="How does KnowledgeOS extract text from PDF documents?",
        expected_answer="KnowledgeOS extracts text page-by-page using PyMuPDF.",
        expected_keywords=("PyMuPDF", "page"),
        expected_source_documents={"ingestion_guide.pdf"},
        expect_unsupported=False,
    ),
    RAGEvaluationSample(
        question="What similarity metric is configured for Qdrant?",
        expected_answer="Qdrant is configured with Cosine similarity.",
        expected_keywords=("cosine", "Qdrant"),
        expected_source_documents={"vector_architecture.pdf"},
        expect_unsupported=False,
    ),
    RAGEvaluationSample(
        question="What is the company's 2025 cafeteria menu?",
        expected_answer="Insufficient information in uploaded documents.",
        expected_keywords=(),
        expected_source_documents=set(),
        expect_unsupported=True,
    ),
]
