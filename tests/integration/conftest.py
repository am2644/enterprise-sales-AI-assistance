from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.core.config import get_settings
from app.main import app

ROOT = Path(__file__).resolve().parents[2]

PASSWORDS = {
    "sales_tehran": "TehranSales@123",
    "analyst_tehran": "TehranAnalyst@123",
    "sales_isfahan": "IsfahanSales@123",
}


def _plain_dsn(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


@pytest.fixture(scope="session", autouse=True)
def apply_migrations():
    alembic_cfg = Config(str(ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(alembic_cfg, "head")


@pytest.fixture(scope="session")
def admin_dsn() -> str:
    return _plain_dsn(get_settings().admin_database_url)


@pytest.fixture(scope="session")
def app_dsn() -> str:
    return _plain_dsn(get_settings().database_url)


@pytest.fixture(scope="session")
def admin_conn(admin_dsn: str):
    with psycopg.connect(admin_dsn, autocommit=True, row_factory=dict_row) as conn:
        yield conn


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def auth_headers(client: TestClient):
    cache: dict[str, dict[str, str]] = {}

    def _headers(username: str) -> dict[str, str]:
        if username not in cache:
            response = client.post(
                "/api/v1/auth/login",
                json={"username": username, "password": PASSWORDS[username]},
            )
            assert response.status_code == 200, response.text
            cache[username] = {"Authorization": f"Bearer {response.json()['access_token']}"}
        return cache[username]

    return _headers


@pytest.fixture
def clean_phase2_data(admin_conn):
    """Remove test-created rows from app.* (admin role) before and after a test."""

    def _cleanup() -> None:
        admin_conn.execute("DELETE FROM app.proforma_audit_log")
        admin_conn.execute("DELETE FROM app.pending_actions")
        admin_conn.execute("DELETE FROM app.proformas")
        admin_conn.execute("DELETE FROM app.behavioral_instructions")

    _cleanup()
    yield
    _cleanup()
