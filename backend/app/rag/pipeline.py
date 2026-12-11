import re
import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.conversations.service import ConversationService
from app.core.logging import get_logger
from app.database.models.workspace import Workspace
from app.rag.answer_generator import AnswerGenerator
from app.rag.citation_service import extract_and_validate_citations
from app.rag.context_builder import build_context
from app.rag.prompt_builder import build_prompts
from app.schemas.rag import (
    AskRequest,
    AskResponse,
    GenerationMetadata,
    RetrievalInfo,
    SourceCitation,
)
from app.schemas.search import SearchFilters, SearchRequest
from app.services.search.retrieval_service import RetrievalService

logger = get_logger(__name__)

INSUFFICIENT_CONTEXT_ANSWER = (
    "I cannot answer this question because the uploaded documents do not contain "
    "sufficient relevant information."
)


class RAGPipelineService:
    """Orchestrates the end-to-end Retrieval-Augmented Generation workflow."""

    def __init__(
        self,
        retrieval_service: RetrievalService | None = None,
        answer_generator: AnswerGenerator | None = None,
        conversation_service: ConversationService | None = None,
    ) -> None:
        self.retrieval_service = retrieval_service or RetrievalService()
        self.answer_generator = answer_generator or AnswerGenerator()
        self.conversation_service = conversation_service or ConversationService()

    def _run_rag_core(
        self,
        question: str,
        history: list,
        filters: SearchFilters | None,
        cfg,
        owner_id: uuid.UUID | None,
        conversation_id: str,
    ) -> tuple[str, list[SourceCitation], bool, bool, RetrievalInfo, GenerationMetadata]:
        """Execute retrieval, context construction, prompt building, generation, and citation validation."""
        search_req = SearchRequest(
            query=question,
            top_k=cfg.top_k,
            score_threshold=cfg.score_threshold,
            filters=filters,
        )
        search_resp = self.retrieval_service.search(search_req, owner_id=owner_id)

        context_items = build_context(
            results=search_resp.results,
            max_context_chars=cfg.max_context_chars,
            min_score=cfg.score_threshold,
        )

        top_score = (
            max((r.score for r in search_resp.results), default=None)
            if search_resp.results
            else None
        )
        retrieval_info = RetrievalInfo(
            retrieved_count=search_resp.total_results,
            selected_count=len(context_items),
            top_score=top_score,
            retrieval_time_ms=search_resp.execution_time_ms,
        )

        if not context_items:
            gen_meta = GenerationMetadata(
                provider="none",
                model="none",
                response_style=cfg.response_style,
                generation_time_ms=0.0,
            )
            return (
                INSUFFICIENT_CONTEXT_ANSWER,
                [],
                False,
                True,
                retrieval_info,
                gen_meta,
            )

        system_prompt, user_prompt = build_prompts(
            question=question,
            context_items=context_items,
            history=history,
            response_style=cfg.response_style,
        )

        generated = self.answer_generator.generate_answer(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=cfg.temperature,
            max_tokens=cfg.max_tokens,
        )

        llm_resp = generated.response
        gen_meta = GenerationMetadata(
            provider=llm_resp.provider,
            model=llm_resp.model,
            response_style=cfg.response_style,
            generation_time_ms=generated.generation_time_ms,
            prompt_tokens=llm_resp.prompt_tokens,
            completion_tokens=llm_resp.completion_tokens,
            total_tokens=llm_resp.total_tokens,
        )

        if generated.insufficient_evidence:
            sanitized_refusal, _, rejected_ids = extract_and_validate_citations(
                answer_text=llm_resp.content,
                context_items=[],
                fallback_if_uncited=False,
            )
            sanitized_refusal = re.sub(r"[ \t]+([.,;:!?])", r"\1", sanitized_refusal).strip()
            if rejected_ids:
                logger.info(
                    "Stripped citation tags %s from insufficient-evidence response for conversation %s",
                    rejected_ids,
                    conversation_id,
                )
            return sanitized_refusal, [], False, True, retrieval_info, gen_meta

        sanitized_answer, citations, rejected_ids = extract_and_validate_citations(
            answer_text=llm_resp.content,
            context_items=context_items,
            fallback_if_uncited=False,
        )
        if rejected_ids:
            logger.warning(
                "Stripped unsupported citation IDs %s for conversation %s",
                rejected_ids,
                conversation_id,
            )

        is_grounded = len(citations) > 0
        return sanitized_answer, citations, is_grounded, False, retrieval_info, gen_meta

    def ask(
        self,
        request: AskRequest,
        owner_id: uuid.UUID | None = None,
        db: Session | None = None,
    ) -> AskResponse:
        """Execute Question -> Validation -> DB History -> Retrieval -> Generation -> Persistent Citations -> Answer."""
        if (
            db is not None
            and owner_id is not None
            and request.filters is not None
            and request.filters.workspace_id is not None
        ):
            ws = db.get(Workspace, request.filters.workspace_id)
            if not ws or ws.owner_id != owner_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have permission to access this workspace.",
                )

        cfg = request.response_config

        if db is None:
            conversation_id = self.conversation_service.resolve_conversation_id(
                request.conversation_id
            )
            history = self.conversation_service.get_history(
                conversation_id,
                owner_id=owner_id,
            )
            answer, citations, grounded, insufficient, retrieval_info, gen_meta = self._run_rag_core(
                question=request.question,
                history=history,
                filters=request.filters,
                cfg=cfg,
                owner_id=owner_id,
                conversation_id=conversation_id,
            )
            self.conversation_service.append_exchange(
                conversation_id=conversation_id,
                question=request.question,
                answer=answer,
                owner_id=owner_id,
            )
            return AskResponse(
                question=request.question,
                answer=answer,
                sources=citations,
                conversation_id=conversation_id,
                grounded=grounded,
                insufficient_context=insufficient,
                retrieval_info=retrieval_info,
                generation_metadata=gen_meta,
            )

        if owner_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
            )

        effective_filters = request.filters
        if request.conversation_id and request.conversation_id.strip():
            try:
                conv_uuid = uuid.UUID(request.conversation_id.strip())
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Invalid conversation ID format.",
                ) from exc

            conv = self.conversation_service.get_conversation(db, conv_uuid, owner_id=owner_id)
            if conv.workspace_id is not None:
                if (
                    request.filters is not None
                    and request.filters.workspace_id is not None
                    and request.filters.workspace_id != conv.workspace_id
                ):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Workspace filter does not match this conversation's workspace.",
                    )
                if request.filters is None:
                    effective_filters = SearchFilters(workspace_id=conv.workspace_id)
                elif request.filters.workspace_id is None:
                    effective_filters = request.filters.model_copy(
                        update={"workspace_id": conv.workspace_id}
                    )

            history = self.conversation_service.get_recent_history_turns(
                db, conv.id, owner_id=owner_id
            )
            is_new_conversation = False
        else:
            ws_id = request.filters.workspace_id if request.filters else None
            conv = self.conversation_service.create_conversation(
                db,
                owner_id=owner_id,
                workspace_id=ws_id,
                title=ConversationService.derive_title(request.question),
            )
            history = []
            is_new_conversation = True

        # Persist the user question and commit BEFORE external network calls so no DB transaction stays open.
        user_msg = self.conversation_service.save_message(
            db,
            conversation_id=conv.id,
            owner_id=owner_id,
            role="user",
            content=request.question,
        )
        conv_id = conv.id
        user_msg_id = user_msg.id
        if hasattr(db, "in_transaction") and db.in_transaction():
            db.rollback()

        try:
            answer, citations, grounded, insufficient, retrieval_info, gen_meta = self._run_rag_core(
                question=request.question,
                history=history,
                filters=effective_filters,
                cfg=cfg,
                owner_id=owner_id,
                conversation_id=str(conv_id),
            )
        except Exception:
            self.conversation_service.rollback_failed_turn(
                db,
                conversation_id=conv_id,
                owner_id=owner_id,
                user_message_id=user_msg_id,
                delete_conversation=is_new_conversation,
            )
            raise

        retrieval_meta = {
            "grounded": grounded,
            "insufficient_context": insufficient,
            "retrieval_info": retrieval_info.model_dump(mode="json"),
            "generation_metadata": gen_meta.model_dump(mode="json"),
        }
        serialized_citations = [c.model_dump(mode="json") for c in citations]

        try:
            self.conversation_service.save_message(
                db,
                conversation_id=conv_id,
                owner_id=owner_id,
                role="assistant",
                content=answer,
                citations=serialized_citations,
                retrieval_metadata=retrieval_meta,
            )
        except Exception:
            self.conversation_service.rollback_failed_turn(
                db,
                conversation_id=conv_id,
                owner_id=owner_id,
                user_message_id=user_msg_id,
                delete_conversation=is_new_conversation,
            )
            raise

        return AskResponse(
            question=request.question,
            answer=answer,
            sources=citations,
            conversation_id=str(conv_id),
            grounded=grounded,
            insufficient_context=insufficient,
            retrieval_info=retrieval_info,
            generation_metadata=gen_meta,
        )
