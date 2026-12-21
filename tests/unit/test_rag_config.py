"""Unit tests for Phase 3 RAG settings and fallback chains."""

from app.core.config import Settings


def test_rag_defaults_and_avalai_fallback_chain():
    settings = Settings(
        _env_file=None,
        avalai_api_key="avalai-secret",
        avalai_api_url="https://api.avalai.ir/v1",
    )
    assert settings.openai_embedding_model == "text-embedding-3-small"
    assert settings.embedding_dimensions == 1536
    assert settings.rerank_model == "cohere-rerank-v4.0-fast"
    assert settings.rerank_timeout_seconds == 10.0
    assert settings.embedding_timeout_seconds == 15.0
    assert settings.knowledge_dir == "erp/knowledge"

    assert settings.resolved_openai_api_key == "avalai-secret"
    assert settings.resolved_openai_base_url == "https://api.avalai.ir/v1"
    assert settings.resolved_rerank_api_key == "avalai-secret"
    assert settings.resolved_rerank_base_url == "https://api.avalai.ir/v1"


def test_openai_and_rerank_explicit_overrides_take_precedence():
    settings = Settings(
        _env_file=None,
        avalai_api_key="avalai-secret",
        avalai_api_url="https://api.avalai.ir/v1",
        openai_api_key="openai-secret",
        openai_base_url="https://openai.example/v1",
        rerank_api_key="rerank-secret",
        rerank_base_url="https://rerank.example/v1",
    )
    assert settings.resolved_openai_api_key == "openai-secret"
    assert settings.resolved_openai_base_url == "https://openai.example/v1"
    assert settings.resolved_rerank_api_key == "rerank-secret"
    assert settings.resolved_rerank_base_url == "https://rerank.example/v1"


def test_rerank_falls_back_to_openai_key_before_avalai():
    settings = Settings(
        _env_file=None,
        avalai_api_key="avalai-secret",
        openai_api_key="openai-secret",
    )
    assert settings.resolved_rerank_api_key == "openai-secret"
