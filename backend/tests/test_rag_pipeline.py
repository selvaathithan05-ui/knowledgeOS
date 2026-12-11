from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.conversations.service import ConversationService
from app.evaluation.dataset import SAMPLE_RAG_EVAL_DATASET
from app.evaluation.evaluator import evaluate_rag_responses
from app.llm.base import LLMError, LLMResponse
from app.rag.answer_generator import AnswerGenerator
from app.rag.pipeline import INSUFFICIENT_CONTEXT_ANSWER, RAGPipelineService
from app.schemas.rag import AskRequest, ResponseConfig
from app.schemas.search import SearchResponse, SearchResultItem


def _search_resp(items: list[SearchResultItem]) -> SearchResponse:
    return SearchResponse(
        query="q",
        total_results=len(items),
        top_k=5,
        score_threshold=0.25,
        execution_time_ms=12.5,
        results=items,
    )


def test_ask_request_validation():
    with pytest.raises(ValidationError):
        AskRequest(question="   ")


def test_rag_pipeline_success_and_conversation_isolation():
    mock_retrieval = MagicMock()
    mock_retrieval.search.return_value = _search_resp([
        SearchResultItem(
            chunk_id="c-1",
            document_id="doc-1",
            document_name="ingestion_guide.pdf",
            content="KnowledgeOS extracts text page-by-page using PyMuPDF.",
            page_number=2,
            score=0.92,
        )
    ])

    mock_llm = MagicMock()
    mock_llm.generate.return_value = LLMResponse(
        content="KnowledgeOS uses PyMuPDF to extract text page-by-page [1]. Also [42].",
        provider="openai",
        model="gpt-4o-mini",
        total_tokens=75,
    )

    conv_service = ConversationService()
    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=mock_llm),
        conversation_service=conv_service,
    )

    resp1 = pipeline.ask(AskRequest(question="How does PDF extraction work?", conversation_id="conv-a"))
    assert resp1.grounded is True
    assert resp1.insufficient_context is False
    assert "[42]" not in resp1.answer
    assert "[1]" in resp1.answer
    assert len(resp1.sources) == 1
    assert resp1.sources[0].document_name == "ingestion_guide.pdf"

    # Follow-up in conv-a sees history; conv-b is isolated
    pipeline.ask(AskRequest(question="What library does it use?", conversation_id="conv-a"))
    second_user_prompt = mock_llm.generate.call_args_list[1].kwargs["user_prompt"]
    assert "How does PDF extraction work?" in second_user_prompt

    pipeline.ask(AskRequest(question="New topic", conversation_id="conv-b"))
    isolated_prompt = mock_llm.generate.call_args_list[2].kwargs["user_prompt"]
    assert "How does PDF extraction work?" not in isolated_prompt


def test_rag_pipeline_empty_and_insufficient_context():
    mock_retrieval = MagicMock()
    mock_retrieval.search.return_value = _search_resp([])
    mock_llm = MagicMock()

    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=mock_llm),
        conversation_service=ConversationService(),
    )

    resp = pipeline.ask(AskRequest(question="What is the 2025 cafeteria menu?"))
    assert resp.insufficient_context is True
    assert resp.grounded is False
    assert resp.sources == []
    assert resp.answer == INSUFFICIENT_CONTEXT_ANSWER
    mock_llm.generate.assert_not_called()

    # Low-score insufficient context
    mock_retrieval.search.return_value = _search_resp([
        SearchResultItem(
            chunk_id="c-low",
            document_id="doc-1",
            document_name="notes.txt",
            content="Unrelated low confidence snippet.",
            score=0.10,
        )
    ])
    resp_low = pipeline.ask(
        AskRequest(
            question="Something unrelated",
            response_config=ResponseConfig(score_threshold=0.5),
        )
    )
    assert resp_low.insufficient_context is True
    mock_llm.generate.assert_not_called()


def test_rag_pipeline_handles_retrieval_and_llm_failures():
    mock_retrieval = MagicMock()
    mock_retrieval.search.side_effect = HTTPException(status_code=503, detail="Qdrant unavailable")
    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=MagicMock()),
        conversation_service=ConversationService(),
    )
    with pytest.raises(HTTPException) as exc_info:
        pipeline.ask(AskRequest(question="Hello?"))
    assert exc_info.value.status_code == 503

    # LLM failure
    mock_retrieval.search.side_effect = None
    mock_retrieval.search.return_value = _search_resp([
        SearchResultItem(
            chunk_id="c-1",
            document_id="doc-1",
            document_name="guide.pdf",
            content="Valid context.",
            score=0.9,
        )
    ])
    mock_llm = MagicMock()
    mock_llm.generate.side_effect = LLMError("Rate limit exceeded")
    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=mock_llm),
        conversation_service=ConversationService(),
    )
    with pytest.raises(HTTPException) as exc_info:
        pipeline.ask(AskRequest(question="Hello?"))
    assert exc_info.value.status_code == 502


def test_rag_evaluation_suite():
    mock_retrieval = MagicMock()
    mock_llm = MagicMock()
    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=mock_llm),
        conversation_service=ConversationService(),
    )

    responses = []
    # Sample 1
    mock_retrieval.search.return_value = _search_resp([
        SearchResultItem(
            chunk_id="c1",
            document_id="d1",
            document_name="ingestion_guide.pdf",
            content="KnowledgeOS extracts text page-by-page using PyMuPDF.",
            page_number=1,
            score=0.95,
        )
    ])
    mock_llm.generate.return_value = LLMResponse(
        content="KnowledgeOS extracts text page-by-page using PyMuPDF [1].",
        provider="openai",
        model="gpt-4o-mini",
    )
    responses.append(pipeline.ask(AskRequest(question=SAMPLE_RAG_EVAL_DATASET[0].question)))

    # Sample 2
    mock_retrieval.search.return_value = _search_resp([
        SearchResultItem(
            chunk_id="c2",
            document_id="d2",
            document_name="vector_architecture.pdf",
            content="Qdrant uses Cosine similarity.",
            page_number=3,
            score=0.91,
        )
    ])
    mock_llm.generate.return_value = LLMResponse(
        content="Qdrant is configured with Cosine similarity [1].",
        provider="openai",
        model="gpt-4o-mini",
    )
    responses.append(pipeline.ask(AskRequest(question=SAMPLE_RAG_EVAL_DATASET[1].question)))

    # Sample 3 (unsupported)
    mock_retrieval.search.return_value = _search_resp([])
    responses.append(pipeline.ask(AskRequest(question=SAMPLE_RAG_EVAL_DATASET[2].question)))

    report = evaluate_rag_responses(SAMPLE_RAG_EVAL_DATASET, responses)
    assert report.total_samples == 3
    assert report.answer_relevance_rate == 1.0
    assert report.citation_correctness_rate == 1.0
    assert report.faithfulness_proxy_rate == 1.0
    assert report.unsupported_handling_rate == 1.0


def _sample_chunk_result(chunk_id: str = "c-1", score: float = 0.72) -> SearchResultItem:
    return SearchResultItem(
        chunk_id=chunk_id,
        document_id="doc-1",
        document_name="helios_spec.pdf",
        content="Project Helios deploys 18 solar nodes across Sector-7.",
        page_number=1,
        score=score,
    )


def test_rag_retrieved_chunks_but_explicit_insufficient_evidence():
    mock_retrieval = MagicMock()
    mock_retrieval.search.return_value = _search_resp([_sample_chunk_result(score=0.55)])
    mock_llm = MagicMock()
    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=mock_llm),
        conversation_service=ConversationService(),
    )

    # 1. Marker at beginning of response with stray citation
    mock_llm.generate.return_value = LLMResponse(
        content="[INSUFFICIENT_EVIDENCE] The uploaded documents do not mention Voyager-9 [1].",
        provider="gemini",
        model="gemini-3.5-flash-lite",
        prompt_tokens=30,
        completion_tokens=15,
        total_tokens=45,
    )
    resp = pipeline.ask(AskRequest(question="What is the Voyager-9 altitude?"))
    assert resp.insufficient_context is True
    assert resp.grounded is False
    assert resp.sources == []
    assert "[INSUFFICIENT_EVIDENCE]" not in resp.answer
    assert "[1]" not in resp.answer
    assert resp.retrieval_info.retrieved_count == 1
    assert resp.retrieval_info.selected_count == 1
    assert resp.generation_metadata.model == "gemini-3.5-flash-lite"

    # 2. Marker preceded by introductory text
    mock_llm.generate.return_value = LLMResponse(
        content="After reviewing the available documents, I cannot answer this question. [INSUFFICIENT_EVIDENCE]",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )
    resp_intro = pipeline.ask(AskRequest(question="What is the Voyager-9 altitude?"))
    assert resp_intro.insufficient_context is True
    assert resp_intro.grounded is False
    assert resp_intro.sources == []
    assert "INSUFFICIENT_EVIDENCE" not in resp_intro.answer
    assert "After reviewing the available documents" in resp_intro.answer

    # 3. Marker preceded by multiple whitespace and newline characters
    mock_llm.generate.return_value = LLMResponse(
        content="Reviewed context:\n\n   [INSUFFICIENT_EVIDENCE]\n   No mention of Voyager-9 exists.",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )
    resp_ws = pipeline.ask(AskRequest(question="What is the Voyager-9 altitude?"))
    assert resp_ws.insufficient_context is True
    assert resp_ws.grounded is False
    assert resp_ws.sources == []
    assert "INSUFFICIENT_EVIDENCE" not in resp_ws.answer
    assert "No mention of Voyager-9 exists." in resp_ws.answer

    # 4. Insufficient-evidence phrase without citation
    mock_llm.generate.return_value = LLMResponse(
        content="I cannot answer because the provided documents do not contain sufficient information about Voyager-9.",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )
    resp2 = pipeline.ask(AskRequest(question="What is the Voyager-9 altitude?"))
    assert resp2.insufficient_context is True
    assert resp2.grounded is False
    assert resp2.sources == []

    # 5. Insufficient-evidence phrase accompanied by stray [1] without marker (no dangling space before punctuation)
    mock_llm.generate.return_value = LLMResponse(
        content="The provided documents do not contain sufficient information to answer this question [1].",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )
    resp_cited_refusal = pipeline.ask(AskRequest(question="What is the Voyager-9 altitude?"))
    assert resp_cited_refusal.insufficient_context is True
    assert resp_cited_refusal.grounded is False
    assert resp_cited_refusal.sources == []
    assert "[1]" not in resp_cited_refusal.answer
    assert resp_cited_refusal.answer == "The provided documents do not contain sufficient information to answer this question."

    # 6. Insufficient-evidence phrase accompanied by multiple citations [1][2] and line break preservation
    mock_retrieval.search.return_value = _search_resp([
        _sample_chunk_result(chunk_id="c-1", score=0.55),
        _sample_chunk_result(chunk_id="c-2", score=0.50),
    ])
    mock_llm.generate.return_value = LLMResponse(
        content="After checking the files [1][2], the available documents do not mention Voyager-9 [1]!\nPlease upload specs [2]?",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )
    resp_multi_cited = pipeline.ask(AskRequest(question="What is the Voyager-9 altitude?"))
    assert resp_multi_cited.insufficient_context is True
    assert resp_multi_cited.grounded is False
    assert resp_multi_cited.sources == []
    assert "[1]" not in resp_multi_cited.answer
    assert "[2]" not in resp_multi_cited.answer
    assert resp_multi_cited.answer == (
        "After checking the files, the available documents do not mention Voyager-9!\nPlease upload specs?"
    )


def test_rag_normal_answer_containing_word_insufficient_stays_grounded():
    mock_retrieval = MagicMock()
    mock_retrieval.search.return_value = _search_resp([_sample_chunk_result()])
    mock_llm = MagicMock()
    mock_llm.generate.return_value = LLMResponse(
        content="According to the audit, legacy cooling was insufficient for peak load, so 18 solar nodes were upgraded [1].",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )

    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=mock_llm),
        conversation_service=ConversationService(),
    )
    resp = pipeline.ask(AskRequest(question="Why were solar nodes upgraded?"))
    assert resp.insufficient_context is False
    assert resp.grounded is True
    assert len(resp.sources) == 1
    assert resp.sources[0].citation_id == 1


def test_rag_retrieved_chunks_uncited_and_invalid_citations():
    mock_retrieval = MagicMock()
    mock_retrieval.search.return_value = _search_resp([_sample_chunk_result()])
    mock_llm = MagicMock()

    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=mock_llm),
        conversation_service=ConversationService(),
    )

    # Normal answer with no citation tags -> ungrounded, NOT falsely labeled insufficient_context
    mock_llm.generate.return_value = LLMResponse(
        content="Project Helios deploys 18 solar nodes.",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )
    resp_uncited = pipeline.ask(AskRequest(question="How many solar nodes?"))
    assert resp_uncited.insufficient_context is False
    assert resp_uncited.grounded is False
    assert resp_uncited.sources == []

    # Answer citing ONLY invalid citation ID [99] -> stripped, ungrounded, empty sources
    mock_llm.generate.return_value = LLMResponse(
        content="Project Helios deploys 18 solar nodes [99].",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )
    resp_invalid = pipeline.ask(AskRequest(question="How many solar nodes?"))
    assert resp_invalid.insufficient_context is False
    assert resp_invalid.grounded is False
    assert resp_invalid.sources == []
    assert "[99]" not in resp_invalid.answer


def test_rag_safety_refusal_distinct_from_insufficient_evidence():
    mock_retrieval = MagicMock()
    mock_retrieval.search.return_value = _search_resp([_sample_chunk_result()])
    mock_llm = MagicMock()
    mock_llm.generate.return_value = LLMResponse(
        content="I cannot assist with that request because it violates safety guidelines.",
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )

    pipeline = RAGPipelineService(
        retrieval_service=mock_retrieval,
        answer_generator=AnswerGenerator(provider=mock_llm),
        conversation_service=ConversationService(),
    )
    resp = pipeline.ask(AskRequest(question="Unsafe request"))
    assert resp.insufficient_context is False
    assert resp.grounded is False
    assert resp.sources == []

    # Check schema serialization preserves frontend contract keys cleanly
    dumped = resp.model_dump()
    assert set(dumped.keys()) == {
        "question",
        "answer",
        "sources",
        "conversation_id",
        "grounded",
        "insufficient_context",
        "retrieval_info",
        "generation_metadata",
    }
