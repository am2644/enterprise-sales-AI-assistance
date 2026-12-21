from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient

from app.main import app
from app.proformas import service as proformas_service

CONTROL_DRAFT = {
    "customer_id": 1,
    "service_id": 1,
    "users_count": 5,
    "months_count": 2,
    "discount_pct": 10,
}


def _prepare(client, headers):
    response = client.post(
        "/api/v1/proformas/drafts", json=CONTROL_DRAFT, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def _confirm(client, headers, token):
    return client.post(
        f"/api/v1/proformas/actions/{token}/confirm", headers=headers
    )


def test_five_concurrent_confirmations_create_exactly_one_proforma(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")
    preview = _prepare(client, headers)
    token = preview["confirmation_token"]
    key = preview["idempotency_key"]
    barrier = Barrier(5)

    def attempt(_index: int):
        barrier.wait(timeout=15)
        return client.post(
            f"/api/v1/proformas/actions/{token}/confirm", headers=headers
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(pool.map(attempt, range(5)))

    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses
    ]
    bodies = [response.json() for response in responses]
    assert sum(1 for body in bodies if body["already_executed"] is False) == 1
    assert sum(1 for body in bodies if body["already_executed"] is True) == 4
    assert len({body["proforma"]["id"] for body in bodies}) == 1
    assert all(body["proforma"]["final_amount_rial"] == 28_800_000 for body in bodies)
    assert all(body["proforma"]["qty"] == 10 for body in bodies)

    proforma_rows = admin_conn.execute(
        "SELECT id, final_amount_rial FROM app.proformas WHERE idempotency_key = %s",
        (key,),
    ).fetchall()
    assert len(proforma_rows) == 1
    assert proforma_rows[0]["final_amount_rial"] == 28_800_000
    assert admin_conn.execute(
        "SELECT count(*) AS n FROM app.proformas"
    ).fetchone()["n"] == 1
    assert admin_conn.execute(
        "SELECT count(*) AS n FROM app.proforma_audit_log"
    ).fetchone()["n"] == 1
    pending = admin_conn.execute(
        """
        SELECT status, result_proforma_id
        FROM app.pending_actions
        WHERE confirmation_token = %s::uuid
        """,
        (token,),
    ).fetchone()
    assert pending["status"] == "executed"
    assert pending["result_proforma_id"] == proforma_rows[0]["id"]


def test_mid_transaction_fault_rolls_back_everything(
    client, auth_headers, admin_conn, clean_phase2_data, monkeypatch
):
    headers = auth_headers("sales_tehran")
    preview = _prepare(client, headers)
    token = preview["confirmation_token"]
    key = preview["idempotency_key"]

    def boom() -> None:
        raise RuntimeError("simulated crash after proforma insert")

    monkeypatch.setattr(proformas_service, "_after_proforma_insert_hook", boom)
    with TestClient(app, raise_server_exceptions=False) as crash_client:
        crashed = crash_client.post(
            f"/api/v1/proformas/actions/{token}/confirm", headers=headers
        )
    assert crashed.status_code == 500

    assert admin_conn.execute(
        "SELECT count(*) AS n FROM app.proformas"
    ).fetchone()["n"] == 0
    assert admin_conn.execute(
        "SELECT count(*) AS n FROM app.proforma_audit_log"
    ).fetchone()["n"] == 0
    pending = admin_conn.execute(
        """
        SELECT status, result_proforma_id, executed_at
        FROM app.pending_actions
        WHERE confirmation_token = %s::uuid
        """,
        (token,),
    ).fetchone()
    assert pending["status"] == "pending"
    assert pending["result_proforma_id"] is None
    assert pending["executed_at"] is None

    # After the fault is removed the same token executes exactly once.
    monkeypatch.setattr(proformas_service, "_after_proforma_insert_hook", None)
    recovered = _confirm(client, headers, token)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["already_executed"] is False
    assert admin_conn.execute(
        "SELECT count(*) AS n FROM app.proformas WHERE idempotency_key = %s", (key,)
    ).fetchone()["n"] == 1
    assert admin_conn.execute(
        "SELECT count(*) AS n FROM app.proforma_audit_log"
    ).fetchone()["n"] == 1
    assert admin_conn.execute(
        """
        SELECT status FROM app.pending_actions
        WHERE confirmation_token = %s::uuid
        """,
        (token,),
    ).fetchone()["status"] == "executed"


def test_price_change_invalidates_pending_action_with_409(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")
    preview = _prepare(client, headers)
    token = preview["confirmation_token"]
    key = preview["idempotency_key"]

    original_price = admin_conn.execute(
        "SELECT price_rial FROM source.services WHERE id = 1"
    ).fetchone()["price_rial"]
    assert original_price == 3_200_000
    new_price = original_price + 500_000
    try:
        admin_conn.execute(
            "UPDATE source.services SET price_rial = %s WHERE id = 1", (new_price,)
        )
        response = _confirm(client, headers, token)
        assert response.status_code == 409, response.text
        detail = response.json()["detail"]
        assert "price changed" in detail.lower()
        assert "fresh confirmation is required" in detail.lower()
        assert str(original_price) in detail
        assert str(new_price) in detail

        pending = admin_conn.execute(
            """
            SELECT status, invalidation_reason, result_proforma_id, executed_at
            FROM app.pending_actions
            WHERE confirmation_token = %s::uuid
            """,
            (token,),
        ).fetchone()
        assert pending["status"] == "invalidated"
        assert pending["result_proforma_id"] is None
        assert pending["executed_at"] is None
        reason = pending["invalidation_reason"]
        assert reason is not None
        assert "price changed" in reason.lower()
        assert str(original_price) in reason
        assert str(new_price) in reason

        assert admin_conn.execute(
            "SELECT count(*) AS n FROM app.proformas WHERE idempotency_key = %s", (key,)
        ).fetchone()["n"] == 0
        assert admin_conn.execute(
            "SELECT count(*) AS n FROM app.proforma_audit_log"
        ).fetchone()["n"] == 0

        # Status recovery reports the invalidated state and reason.
        status_response = client.get(
            f"/api/v1/proformas/actions/{token}/status", headers=headers
        )
        assert status_response.status_code == 200
        status_body = status_response.json()
        assert status_body["status"] == "invalidated"
        assert status_body["invalidation_reason"] == reason
        assert status_body["proforma_id"] is None
        assert status_body["executed_at"] is None

        # Repeated confirm stays 409 and never inserts a proforma.
        again = _confirm(client, headers, token)
        assert again.status_code == 409
        assert "invalidated" in again.json()["detail"].lower()
        assert admin_conn.execute(
            "SELECT count(*) AS n FROM app.proformas"
        ).fetchone()["n"] == 0
    finally:
        admin_conn.execute(
            "UPDATE source.services SET price_rial = %s WHERE id = 1",
            (original_price,),
        )

    assert admin_conn.execute(
        "SELECT price_rial FROM source.services WHERE id = 1"
    ).fetchone()["price_rial"] == original_price


def test_tier_downgrade_invalidates_pending_action(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")
    original_tier = admin_conn.execute(
        "SELECT tier FROM source.customers WHERE id = 1"
    ).fetchone()["tier"]
    assert original_tier == "gold"
    preview = _prepare(client, headers)
    token = preview["confirmation_token"]
    try:
        admin_conn.execute(
            "UPDATE source.customers SET tier = 'standard' WHERE id = 1"
        )
        response = _confirm(client, headers, token)
        assert response.status_code == 409, response.text
        assert "discount" in response.json()["detail"].lower()
        pending = admin_conn.execute(
            """
            SELECT status, invalidation_reason
            FROM app.pending_actions
            WHERE confirmation_token = %s::uuid
            """,
            (token,),
        ).fetchone()
        assert pending["status"] == "invalidated"
        assert "discount_pct 10" in pending["invalidation_reason"]
        assert "standard" in pending["invalidation_reason"]
        assert admin_conn.execute(
            "SELECT count(*) AS n FROM app.proformas"
        ).fetchone()["n"] == 0
    finally:
        admin_conn.execute(
            "UPDATE source.customers SET tier = %s WHERE id = 1", (original_tier,)
        )

    assert admin_conn.execute(
        "SELECT tier FROM source.customers WHERE id = 1"
    ).fetchone()["tier"] == "gold"


def test_service_deactivation_invalidates_pending_action(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")
    preview = _prepare(client, headers)
    token = preview["confirmation_token"]
    try:
        admin_conn.execute("UPDATE source.services SET active = false WHERE id = 1")
        response = _confirm(client, headers, token)
        assert response.status_code == 409, response.text
        assert "no longer active" in response.json()["detail"].lower()
        pending = admin_conn.execute(
            """
            SELECT status, invalidation_reason
            FROM app.pending_actions
            WHERE confirmation_token = %s::uuid
            """,
            (token,),
        ).fetchone()
        assert pending["status"] == "invalidated"
        assert "no longer active" in pending["invalidation_reason"].lower()
        assert admin_conn.execute(
            "SELECT count(*) AS n FROM app.proformas"
        ).fetchone()["n"] == 0
    finally:
        admin_conn.execute("UPDATE source.services SET active = true WHERE id = 1")

    assert admin_conn.execute(
        "SELECT active FROM source.services WHERE id = 1"
    ).fetchone()["active"] is True
