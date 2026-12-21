from datetime import date
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


def to_sqlalchemy_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str = "postgresql+psycopg://erp_app:erp_app_local_demo@127.0.0.1:55432/erp"
    admin_database_url: str = "postgresql+psycopg://erp:local_demo@127.0.0.1:55432/erp"
    erp_app_db_password: str = "erp_app_local_demo"

    jwt_secret_key: str = "local-dev-only-change-me"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60

    base_date: date = date(2026, 12, 31)

    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = "deepseek-v4-flash"
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 2
    llm_temperature: float = 0.0
    agent_max_tool_iterations: int = 8

    cors_origins: str = "http://localhost:3000"

    avalai_api_key: str = ""
    avalai_api_url: str = "https://api.avalai.ir/v1"

    openai_api_key: str = ""
    openai_base_url: str = ""
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    rerank_api_key: str = ""
    rerank_base_url: str = ""
    rerank_model: str = "cohere-rerank-v4.0-fast"
    rerank_timeout_seconds: float = 10.0
    embedding_timeout_seconds: float = 15.0

    knowledge_dir: str = "erp/knowledge"

    @property
    def sqlalchemy_database_url(self) -> str:
        return to_sqlalchemy_url(self.database_url)

    @property
    def sqlalchemy_admin_database_url(self) -> str:
        return to_sqlalchemy_url(self.admin_database_url)

    @property
    def resolved_llm_api_key(self) -> str:
        return self.llm_api_key or self.openai_api_key or self.avalai_api_key

    @property
    def resolved_llm_base_url(self) -> str:
        return self.llm_base_url or self.openai_base_url or self.avalai_api_url

    @property
    def cors_origins_list(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]

    @property
    def resolved_openai_api_key(self) -> str:
        return self.openai_api_key or self.avalai_api_key

    @property
    def resolved_openai_base_url(self) -> str:
        return self.openai_base_url or self.avalai_api_url

    @property
    def resolved_rerank_api_key(self) -> str:
        return self.rerank_api_key or self.openai_api_key or self.avalai_api_key

    @property
    def resolved_rerank_base_url(self) -> str:
        return self.rerank_base_url or self.avalai_api_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
