"""REST endpoints for chat, conversations, and agent traces."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.agent.llm_client import LLMClient, build_llm_client
from app.agent.orchestrator import AgentHistoryService, AgentOrchestrator
from app.agent.schemas import (
    ChatRequest,
    ChatResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    TraceListResponse,
    TraceOut,
    TraceStatus,
)
from app.auth.dependencies import get_current_user
from app.auth.schemas import UserContext
from app.core.config import get_settings
from app.core.db import get_db
from app.rag.clients import EmbeddingClient, RerankClient
from app.rag.router import get_embedding_client, get_rerank_client

router = APIRouter(tags=["agent"])


def get_llm_client() -> LLMClient:
    return build_llm_client(get_settings())


def get_agent_orchestrator(
    session: Annotated[Session, Depends(get_db)],
    llm_client: Annotated[LLMClient, Depends(get_llm_client)],
    embedding_client: Annotated[EmbeddingClient, Depends(get_embedding_client)],
    rerank_client: Annotated[RerankClient | None, Depends(get_rerank_client)],
) -> AgentOrchestrator:
    return AgentOrchestrator(
        session=session,
        llm_client=llm_client,
        embedding_client=embedding_client,
        rerank_client=rerank_client,
    )


def get_history_service(
    session: Annotated[Session, Depends(get_db)],
) -> AgentHistoryService:
    return AgentHistoryService(session)


CurrentUserDep = Annotated[UserContext, Depends(get_current_user)]
OrchestratorDep = Annotated[AgentOrchestrator, Depends(get_agent_orchestrator)]
HistoryDep = Annotated[AgentHistoryService, Depends(get_history_service)]


@router.post("/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    user: CurrentUserDep,
    orchestrator: OrchestratorDep,
) -> ChatResponse:
    return orchestrator.chat(user, payload.message, payload.conversation_id)


@router.get("/conversations", response_model=ConversationListResponse)
def list_conversations(
    user: CurrentUserDep,
    history: HistoryDep,
) -> ConversationListResponse:
    return history.list_conversations(user)


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
)
def get_conversation(
    conversation_id: UUID,
    user: CurrentUserDep,
    history: HistoryDep,
) -> ConversationDetailResponse:
    return history.get_conversation(user, conversation_id)


@router.get("/traces", response_model=TraceListResponse)
def list_traces(
    user: CurrentUserDep,
    history: HistoryDep,
    conversation_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[TraceStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TraceListResponse:
    return history.list_traces(
        user,
        conversation_id=conversation_id,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.get("/traces/{trace_id}", response_model=TraceOut)
def get_trace(
    trace_id: int,
    user: CurrentUserDep,
    history: HistoryDep,
) -> TraceOut:
    return history.get_trace(user, trace_id)
