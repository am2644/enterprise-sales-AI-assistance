"""REST endpoints for knowledge document listing and temporal hybrid search."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserContext
from app.core.config import get_settings
from app.core.db import get_db
from app.rag.clients import (
    EmbeddingClient,
    RerankClient,
    build_embedding_client,
    build_rerank_client,
)
from app.rag.retriever import KnowledgeRetriever
from app.rag.schemas import (
    KnowledgeDocumentListResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def get_embedding_client() -> EmbeddingClient:
    return build_embedding_client(get_settings())


def get_rerank_client() -> RerankClient | None:
    return build_rerank_client(get_settings())


def get_knowledge_retriever(
    session: Annotated[Session, Depends(get_db)],
    embedding_client: Annotated[EmbeddingClient, Depends(get_embedding_client)],
    rerank_client: Annotated[RerankClient | None, Depends(get_rerank_client)],
) -> KnowledgeRetriever:
    return KnowledgeRetriever(session, embedding_client, rerank_client)


RetrieverDep = Annotated[KnowledgeRetriever, Depends(get_knowledge_retriever)]
CurrentUserDep = Annotated[UserContext, Depends(get_current_user)]


@router.get("/documents", response_model=KnowledgeDocumentListResponse)
def list_documents(
    user: CurrentUserDep,
    retriever: RetrieverDep,
) -> KnowledgeDocumentListResponse:
    return retriever.list_documents()


@router.post("/search", response_model=KnowledgeSearchResponse)
def search_knowledge(
    payload: KnowledgeSearchRequest,
    user: CurrentUserDep,
    retriever: RetrieverDep,
) -> KnowledgeSearchResponse:
    return retriever.search(payload)
