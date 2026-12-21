from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import get_settings

LOGIN_CASES = [
    ("sales_tehran", "TehranSales@123", "کارشناس فروش تهران", "sales", "تهران"),
    ("analyst_tehran", "TehranAnalyst@123", "تحلیلگر تهران", "analyst", "تهران"),
    ("sales_isfahan", "IsfahanSales@123", "کارشناس فروش اصفهان", "sales", "اصفهان"),
]

DEC_RANGE = {"start_date": "2026-12-01", "end_date": "2026-12-31"}
FULL_RANGE = {"start_date": "2025-01-01", "end_date": "2026-12-31"}

REPORT_CALLS = [
    pytest.param("/api/v1/reports/net-sales", DEC_RANGE, id="net-sales"),
    pytest.param("/api/v1/reports/top-services", DEC_RANGE, id="top-services"),
    pytest.param("/api/v1/reports/overdue-customers", {}, id="overdue-customers"),
    pytest.param("/api/v1/reports/active-customers", {}, id="active-customers"),
    pytest.param("/api/v1/reports/monthly-comparison", {}, id="monthly-comparison"),
    pytest.param("/api/v1/reports/customer-history/1", FULL_RANGE, id="customer-history"),
]


@pytest.mark.parametrize("username,password,full_name,role,branch", LOGIN_CASES)
def test_login_returns_jwt_and_user_context(client, username, password, full_name, role, branch):
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200
    body = response.json()
    settings = get_settings()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["expires_in"] == settings.jwt_access_token_expire_minutes * 60
    assert body["user"]["username"] == username
    assert body["user"]["full_name"] == full_name
    assert body["user"]["role"] == role
    assert body["user"]["branch"] == branch
    assert body["user"]["is_active"] is True

    claims = jwt.decode(
        body["access_token"],
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )
    assert claims["sub"] == str(body["user"]["id"])
    assert claims["username"] == username
    assert claims["role"] == role
    assert claims["branch"] == branch


@pytest.mark.parametrize(
    "username,password",
    [("sales_tehran", "wrong-password"), ("unknown_user", "TehranSales@123")],
)
def test_login_rejects_invalid_credentials(client, username, password):
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_login_requires_non_empty_fields(client):
    response = client.post("/api/v1/auth/login", json={"username": "", "password": ""})
    assert response.status_code == 422


def test_me_returns_user_context_from_token(client, auth_headers):
    for username, _password, _full_name, role, branch in LOGIN_CASES:
        response = client.get("/api/v1/auth/me", headers=auth_headers(username))
        assert response.status_code == 200
        body = response.json()
        assert body["username"] == username
        assert body["role"] == role
        assert body["branch"] == branch
        assert isinstance(body["user_id"], int)


def test_me_rejects_missing_and_malformed_tokens(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    bad = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert bad.status_code == 401
    wrong_scheme = client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"})
    assert wrong_scheme.status_code == 401


def test_expired_token_is_rejected(client):
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": "1",
        "username": "sales_tehran",
        "role": "sales",
        "branch": "تهران",
        "iat": int((now - timedelta(hours=2)).timestamp()),
        "exp": int((now - timedelta(hours=1)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_token_signed_with_wrong_secret_is_rejected(client):
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": "1",
        "username": "sales_tehran",
        "role": "sales",
        "branch": "تهران",
        "exp": int((now + timedelta(minutes=5)).timestamp()),
    }
    token = jwt.encode(
        payload,
        "a-completely-different-wrong-secret-key-for-tests",
        algorithm=settings.jwt_algorithm,
    )
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


@pytest.mark.parametrize("path,params", REPORT_CALLS)
def test_report_endpoints_require_bearer_token(client, path, params):
    response = client.get(path, params=params)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("path,params", REPORT_CALLS)
def test_report_endpoints_succeed_with_valid_token(client, auth_headers, path, params):
    response = client.get(path, params=params, headers=auth_headers("sales_tehran"))
    assert response.status_code == 200


@pytest.mark.parametrize("path,params", REPORT_CALLS)
def test_branch_query_parameter_is_rejected(client, auth_headers, path, params):
    response = client.get(
        path,
        params={**params, "branch": "اصفهان"},
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 422
