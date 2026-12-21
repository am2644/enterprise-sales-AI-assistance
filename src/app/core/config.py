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
    llm_model: str = ""

    @property
    def sqlalchemy_database_url(self) -> str:
        return to_sqlalchemy_url(self.database_url)

    @property
    def sqlalchemy_admin_database_url(self) -> str:
        return to_sqlalchemy_url(self.admin_database_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()
