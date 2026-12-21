import psycopg
import pytest

TEHRAN = "تهران"
CONTROL_DRAFT = {
    "customer_id": 1,
    "service_id": 1,
    "users_count": 5,
    "months_count": 2,
    "discount_pct": 10,
}
NEW_TABLES = (
    "proformas",
    "pending_actions",
    "proforma_audit_log",
    "behavioral_instructions",
)
NEW_SEQUENCES = (
    "proformas_id_seq",
    "pending_actions_id_seq",
    "proforma_audit_log_id_seq",
    "behavioral_instructions_id_seq",
)


def _prepare(client, headers, body=None, **overrides):
    payload = {**(body if body is not None else CONTROL_DRAFT), **overrides}
    return client.post("/api/v1/proformas/drafts", json=payload, headers=headers)


def _confirm(client, headers, token):
    return client.post(f"/api/v1/proformas/actions/{token}/confirm", headers=headers)


def _count(admin_conn, table: str) -> int:
    return admin_conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]


def _user_id(admin_conn, username: str) -> int:
    return admin_conn.execute(
        "SELECT id FROM app.users WHERE username = %s", (username,)
    ).fetchone()["id"]


def test_full_control_example_two_step_flow(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")

    first = _prepare(client, headers)
    assert first.status_code == 200, first.text
    preview = first.json()
    assert preview["action_type"] == "create_proforma"
    assert preview["status"] == "pending"
    assert preview["branch"] == TEHRAN
    assert preview["customer"] == {
        "id": 1,
        "name": "آریا گستر",
        "branch": TEHRAN,
        "tier": "gold",
    }
    assert preview["service"] == {
        "id": 1,
        "name": "اشتراک مالی",
        "unit": "کاربر در ماه",
        "price_rial": 3_200_000,
    }
    assert preview["qty"] == 10
    assert preview["unit_price_rial"] == 3_200_000
    assert preview["discount_pct"] == 10
    assert preview["gross_amount_rial"] == 32_000_000
    assert preview["final_amount_rial"] == 28_800_000
    assert preview["policy_refs"] == ["OPS-01", "OPS-02", "SAL-02"]
    old_token = preview["confirmation_token"]
    old_key = preview["idempotency_key"]
    assert old_token and old_key

    # Preparing a draft never inserts into app.proformas.
    assert _count(admin_conn, "app.proformas") == 0
    pending = admin_conn.execute(
        """
        SELECT action_type, status, payload, payload_hash, expires_at, result_proforma_id
        FROM app.pending_actions
        WHERE confirmation_token = %s::uuid
        """,
        (old_token,),
    ).fetchone()
    assert pending["action_type"] == "create_proforma"
    assert pending["status"] == "pending"
    assert pending["result_proforma_id"] is None
    assert pending["payload"]["qty"] == 10
    assert pending["payload"]["unit_price_rial"] == 3_200_000
    assert pending["payload"]["gross_amount_rial"] == 32_000_000
    assert pending["payload"]["final_amount_rial"] == 28_800_000
    assert len(pending["payload_hash"]) == 64

    # User 1 changes the request to 6 users and supersedes the old token.
    second = _prepare(
        client,
        headers,
        users_count=6,
        months_count=2,
        supersedes_token=old_token,
    )
    assert second.status_code == 200, second.text
    modified = second.json()
    assert modified["qty"] == 12
    assert modified["gross_amount_rial"] == 38_400_000
    assert modified["final_amount_rial"] == 34_560_000
    new_token = modified["confirmation_token"]
    new_key = modified["idempotency_key"]
    assert new_token != old_token

    old_row = admin_conn.execute(
        "SELECT status FROM app.pending_actions WHERE confirmation_token = %s::uuid",
        (old_token,),
    ).fetchone()
    assert old_row["status"] == "superseded"
    assert _count(admin_conn, "app.proformas") == 0

    # Confirming the superseded token fails with 409 and creates nothing.
    stale = _confirm(client, headers, old_token)
    assert stale.status_code == 409
    assert "superseded" in stale.json()["detail"].lower()
    assert _count(admin_conn, "app.proformas") == 0

    # Confirming the new token creates exactly one proforma + one audit row.
    confirmed = _confirm(client, headers, new_token)
    assert confirmed.status_code == 200, confirmed.text
    outcome = confirmed.json()
    assert outcome["already_executed"] is False
    assert outcome["action_type"] == "create_proforma"
    assert outcome["confirmation_token"] == new_token
    assert outcome["idempotency_key"] == new_key
    assert outcome["policy_refs"] == ["OPS-01", "OPS-02", "SAL-02"]
    proforma = outcome["proforma"]
    assert proforma["customer_id"] == 1
    assert proforma["customer_name"] == "آریا گستر"
    assert proforma["branch"] == TEHRAN
    assert proforma["service_id"] == 1
    assert proforma["service_name"] == "اشتراک مالی"
    assert proforma["qty"] == 12
    assert proforma["unit_price_rial"] == 3_200_000
    assert proforma["discount_pct"] == 10
    assert proforma["gross_amount_rial"] == 38_400_000
    assert proforma["final_amount_rial"] == 34_560_000
    assert proforma["status"] == "open"
    assert proforma["idempotency_key"] == new_key
    assert proforma["created_by_user_id"] == _user_id(admin_conn, "sales_tehran")
    assert proforma["voided_by_user_id"] is None
    assert proforma["voided_at"] is None
    assert proforma["void_reason"] is None
    proforma_id = proforma["id"]

    assert _count(admin_conn, "app.proformas") == 1
    row = admin_conn.execute(
        "SELECT * FROM app.proformas WHERE id = %s", (proforma_id,)
    ).fetchone()
    assert row["final_amount_rial"] == 34_560_000
    assert row["status"] == "open"
    assert row["idempotency_key"] == new_key

    audits = admin_conn.execute(
        "SELECT * FROM app.proforma_audit_log WHERE proforma_id = %s", (proforma_id,)
    ).fetchall()
    assert len(audits) == 1
    assert audits[0]["action"] == "created"
    assert audits[0]["idempotency_key"] == new_key
    assert audits[0]["actor_user_id"] == _user_id(admin_conn, "sales_tehran")
    assert audits[0]["details"]["final_amount_rial"] == 34_560_000
    assert audits[0]["details"]["qty"] == 12

    executed_pending = admin_conn.execute(
        """
        SELECT status, result_proforma_id, executed_at
        FROM app.pending_actions
        WHERE confirmation_token = %s::uuid
        """,
        (new_token,),
    ).fetchone()
    assert executed_pending["status"] == "executed"
    assert executed_pending["result_proforma_id"] == proforma_id
    assert executed_pending["executed_at"] is not None

    # Replaying the same confirmation is idempotent: same proforma, no new rows.
    repeat = _confirm(client, headers, new_token)
    assert repeat.status_code == 200, repeat.text
    repeat_body = repeat.json()
    assert repeat_body["already_executed"] is True
    assert repeat_body["proforma"]["id"] == proforma_id
    assert repeat_body["proforma"]["final_amount_rial"] == 34_560_000
    assert _count(admin_conn, "app.proformas") == 1
    assert _count(admin_conn, "app.proforma_audit_log") == 1

    # List / view are branch-scoped and include the created proforma.
    listed = client.get("/api/v1/proformas", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    assert listed.json()["items"][0]["id"] == proforma_id
    assert listed.json()["metadata"]["branch"] == TEHRAN
    viewed = client.get(f"/api/v1/proformas/{proforma_id}", headers=headers)
    assert viewed.status_code == 200
    assert viewed.json()["id"] == proforma_id
    assert viewed.json()["final_amount_rial"] == 34_560_000


def test_void_lifecycle_preserves_history_and_blocks_delete(
    client, auth_headers, admin_conn, app_dsn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")
    preview = _prepare(client, headers).json()
    proforma = _confirm(client, headers, preview["confirmation_token"]).json()["proforma"]
    proforma_id = proforma["id"]
    sales_uid = _user_id(admin_conn, "sales_tehran")

    void_draft = client.post(
        f"/api/v1/proformas/{proforma_id}/void-draft",
        json={"void_reason": "اشتباه در تعداد"},
        headers=headers,
    )
    assert void_draft.status_code == 200, void_draft.text
    vd = void_draft.json()
    assert vd["action_type"] == "void_proforma"
    assert vd["status"] == "pending"
    assert vd["proforma"]["id"] == proforma_id
    assert vd["proforma"]["status"] == "open"
    assert vd["void_reason"] == "اشتباه در تعداد"
    assert vd["policy_refs"] == ["OPS-01", "OPS-02"]
    void_token = vd["confirmation_token"]
    assert void_token

    # Still open until confirmation.
    assert admin_conn.execute(
        "SELECT status FROM app.proformas WHERE id = %s", (proforma_id,)
    ).fetchone()["status"] == "open"

    confirmed = _confirm(client, headers, void_token)
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["already_executed"] is False
    assert body["action_type"] == "void_proforma"
    assert body["policy_refs"] == ["OPS-01", "OPS-02"]
    voided = body["proforma"]
    assert voided["id"] == proforma_id
    assert voided["status"] == "void"
    assert voided["voided_by_user_id"] == sales_uid
    assert voided["voided_at"] is not None
    assert voided["void_reason"] == "اشتباه در تعداد"
    assert voided["final_amount_rial"] == 28_800_000

    row = admin_conn.execute(
        "SELECT * FROM app.proformas WHERE id = %s", (proforma_id,)
    ).fetchone()
    assert row is not None
    assert row["status"] == "void"
    assert row["voided_at"] is not None
    assert row["voided_by_user_id"] == sales_uid
    assert row["void_reason"] == "اشتباه در تعداد"

    audits = admin_conn.execute(
        """
        SELECT action, actor_user_id, idempotency_key, details
        FROM app.proforma_audit_log
        WHERE proforma_id = %s
        ORDER BY id
        """,
        (proforma_id,),
    ).fetchall()
    assert [audit["action"] for audit in audits] == ["created", "voided"]
    assert all(audit["actor_user_id"] == sales_uid for audit in audits)
    assert audits[1]["idempotency_key"] == vd["idempotency_key"]
    assert audits[1]["details"]["void_reason"] == "اشتباه در تعداد"
    assert audits[1]["details"]["previous_status"] == "open"

    # Repeated void confirmation is idempotent, no duplicate audit rows.
    repeat = _confirm(client, headers, void_token)
    assert repeat.status_code == 200
    assert repeat.json()["already_executed"] is True
    assert repeat.json()["proforma"]["status"] == "void"
    assert _count(admin_conn, "app.proforma_audit_log") == 2

    # Void history is preserved in list and view.
    listed = client.get("/api/v1/proformas", headers=headers).json()
    assert [item["status"] for item in listed["items"]] == ["void"]
    assert listed["items"][0]["id"] == proforma_id
    view = client.get(f"/api/v1/proformas/{proforma_id}", headers=headers).json()
    assert view["status"] == "void"
    assert view["voided_at"] is not None
    void_only = client.get(
        "/api/v1/proformas", params={"status": "void"}, headers=headers
    ).json()
    assert [item["id"] for item in void_only["items"]] == [proforma_id]
    open_only = client.get(
        "/api/v1/proformas", params={"status": "open"}, headers=headers
    ).json()
    assert open_only["items"] == []

    # Preparing another void on an already-voided proforma is rejected.
    again = client.post(
        f"/api/v1/proformas/{proforma_id}/void-draft", json={}, headers=headers
    )
    assert again.status_code == 409

    # erp_app still has no DELETE privilege on proformas or audit log.
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM app.proformas WHERE id = %s", (proforma_id,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM app.proforma_audit_log")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM app.pending_actions")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM app.behavioral_instructions")
    assert _count(admin_conn, "app.proformas") == 1
    assert _count(admin_conn, "app.proforma_audit_log") == 2


@pytest.mark.parametrize("table", NEW_TABLES)
def test_erp_app_privileges_on_new_tables(admin_conn, table):
    qualified = f"app.{table}"
    for privilege in ("SELECT", "INSERT", "UPDATE"):
        row = admin_conn.execute(
            "SELECT has_table_privilege('erp_app', %s, %s) AS allowed",
            (qualified, privilege),
        ).fetchone()
        assert row["allowed"] is True, (table, privilege)
    for privilege in ("DELETE", "TRUNCATE"):
        row = admin_conn.execute(
            "SELECT has_table_privilege('erp_app', %s, %s) AS allowed",
            (qualified, privilege),
        ).fetchone()
        assert row["allowed"] is False, (table, privilege)


@pytest.mark.parametrize("sequence", NEW_SEQUENCES)
def test_erp_app_privileges_on_new_sequences(admin_conn, sequence):
    qualified = f"app.{sequence}"
    for privilege in ("USAGE", "SELECT", "UPDATE"):
        row = admin_conn.execute(
            "SELECT has_sequence_privilege('erp_app', %s, %s) AS allowed",
            (qualified, privilege),
        ).fetchone()
        assert row["allowed"] is True, (sequence, privilege)


def test_status_recovery_endpoint(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")
    first = _prepare(client, headers).json()
    first_token = first["confirmation_token"]
    first_key = first["idempotency_key"]

    by_token = client.get(
        f"/api/v1/proformas/actions/{first_token}/status", headers=headers
    )
    assert by_token.status_code == 200, by_token.text
    body = by_token.json()
    assert body["status"] == "pending"
    assert body["action_type"] == "create_proforma"
    assert body["confirmation_token"] == first_token
    assert body["idempotency_key"] == first_key
    assert body["branch"] == TEHRAN
    assert body["proforma_id"] is None
    assert body["executed_at"] is None
    assert body["invalidation_reason"] is None

    by_key = client.get(
        f"/api/v1/proformas/actions/{first_key}/status", headers=headers
    )
    assert by_key.status_code == 200
    assert by_key.json()["confirmation_token"] == first_token

    second = _prepare(
        client, headers, supersedes_token=first_token
    ).json()
    superseded = client.get(
        f"/api/v1/proformas/actions/{first_token}/status", headers=headers
    )
    assert superseded.status_code == 200
    assert superseded.json()["status"] == "superseded"
    assert superseded.json()["proforma_id"] is None

    confirmed = _confirm(client, headers, second["confirmation_token"]).json()
    proforma_id = confirmed["proforma"]["id"]
    executed = client.get(
        f"/api/v1/proformas/actions/{second['idempotency_key']}/status",
        headers=headers,
    )
    assert executed.status_code == 200
    executed_body = executed.json()
    assert executed_body["status"] == "executed"
    assert executed_body["proforma_id"] == proforma_id
    assert executed_body["executed_at"] is not None

    missing = client.get(
        "/api/v1/proformas/actions/00000000-0000-0000-0000-000000000000/status",
        headers=headers,
    )
    assert missing.status_code == 404
    missing_key = client.get(
        "/api/v1/proformas/actions/no-such-key/status", headers=headers
    )
    assert missing_key.status_code == 404


def test_inactive_service_is_rejected(client, auth_headers, admin_conn, clean_phase2_data):
    headers = auth_headers("sales_tehran")
    service_row = admin_conn.execute(
        "SELECT id, name, active FROM source.services WHERE id = 8"
    ).fetchone()
    assert service_row["active"] is False

    response = client.post(
        "/api/v1/proformas/drafts",
        json={"customer_id": 1, "service_id": 8, "qty": 1, "discount_pct": 0},
        headers=headers,
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "service_inactive"
    assert detail["service_id"] == 8
    assert "غیرفعال" in detail["message"]
    assert _count(admin_conn, "app.pending_actions") == 0
    assert _count(admin_conn, "app.proformas") == 0


def test_discount_cap_exceeded_returns_structured_422(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")
    row = admin_conn.execute(
        "SELECT branch, tier FROM source.customers WHERE id = 1"
    ).fetchone()
    assert row["tier"] == "gold"
    response = _prepare(client, headers, discount_pct=15)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "discount_cap_exceeded"
    assert detail["requested_discount_pct"] == 15
    assert detail["max_allowed_discount_pct"] == 10
    assert detail["suggested_discount_pct"] == 10
    assert detail["customer_tier"] == "gold"
    assert "10" in detail["message"]
    assert "تخفیف" in detail["message"]
    assert _count(admin_conn, "app.pending_actions") == 0

    # Customer 5 is a standard customer in Tehran; cap is 5%.
    standard = admin_conn.execute(
        "SELECT branch, tier FROM source.customers WHERE id = 5"
    ).fetchone()
    assert standard["branch"] == TEHRAN
    assert standard["tier"] == "standard"
    standard_response = _prepare(client, headers, customer_id=5, discount_pct=6)
    assert standard_response.status_code == 422
    standard_detail = standard_response.json()["detail"]
    assert standard_detail["requested_discount_pct"] == 6
    assert standard_detail["max_allowed_discount_pct"] == 5
    assert standard_detail["customer_tier"] == "standard"
    assert "5" in standard_detail["message"]
    assert _count(admin_conn, "app.pending_actions") == 0

    # Exactly at the cap is accepted (not clamped, not rejected).
    accepted = _prepare(client, headers, customer_id=5, discount_pct=5)
    assert accepted.status_code == 200
    assert accepted.json()["discount_pct"] == 5


def test_prepare_validation_rules(client, auth_headers, admin_conn, clean_phase2_data):
    headers = auth_headers("sales_tehran")

    # Direct qty for a non-subscription service works.
    direct = _prepare(
        client,
        headers,
        body={"customer_id": 1, "service_id": 5, "qty": 2, "discount_pct": 5},
    )
    assert direct.status_code == 200, direct.text
    body = direct.json()
    assert body["qty"] == 2
    assert body["gross_amount_rial"] == 190_000_000
    assert body["final_amount_rial"] == 180_500_000

    # Pydantic-level rejections.
    for payload in (
        {"customer_id": 1, "service_id": 1, "qty": 0},
        {"customer_id": 1, "service_id": 1, "qty": -3},
        {"customer_id": 1, "service_id": 1, "qty": 2, "discount_pct": -1},
        {"customer_id": 1, "service_id": 1, "qty": 2, "discount_pct": 5.5},
        {"customer_id": 1, "service_id": 1, "users_count": 5},
        {"customer_id": 0, "service_id": 1, "qty": 1},
    ):
        response = client.post(
            "/api/v1/proformas/drafts", json=payload, headers=headers
        )
        assert response.status_code == 422, payload

    # Subscription service without qty or helpers.
    missing = _prepare(
        client, headers, body={"customer_id": 1, "service_id": 1, "discount_pct": 0}
    )
    assert missing.status_code == 422
    assert missing.json()["detail"]["code"] == "missing_quantity"

    # Subscription helpers on a non-subscription service.
    wrong_unit = _prepare(
        client,
        headers,
        body={
            "customer_id": 1,
            "service_id": 5,
            "users_count": 2,
            "months_count": 3,
        },
    )
    assert wrong_unit.status_code == 422
    assert wrong_unit.json()["detail"]["code"] == "invalid_quantity"

    # qty inconsistent with users_count * months_count.
    mismatch = _prepare(
        client,
        headers,
        body={
            "customer_id": 1,
            "service_id": 1,
            "qty": 11,
            "users_count": 5,
            "months_count": 2,
        },
    )
    assert mismatch.status_code == 422
    detail = mismatch.json()["detail"]
    assert detail["code"] == "quantity_mismatch"
    assert detail["qty"] == 11
    assert detail["computed_qty"] == 10

    # Consistent qty + helpers is accepted.
    consistent = _prepare(
        client,
        headers,
        body={
            "customer_id": 1,
            "service_id": 1,
            "qty": 10,
            "users_count": 5,
            "months_count": 2,
        },
    )
    assert consistent.status_code == 200
    assert consistent.json()["qty"] == 10

    # Unknown customer / service are 404.
    unknown_customer = _prepare(
        client, headers, body={"customer_id": 999999, "service_id": 1, "qty": 1}
    )
    assert unknown_customer.status_code == 404
    unknown_service = _prepare(
        client, headers, body={"customer_id": 1, "service_id": 999999, "qty": 1}
    )
    assert unknown_service.status_code == 404


def test_idempotency_key_reuse_is_rejected(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")
    first = _prepare(client, headers, idempotency_key="fixed-key-1")
    assert first.status_code == 200
    assert first.json()["idempotency_key"] == "fixed-key-1"
    second = _prepare(client, headers, idempotency_key="fixed-key-1")
    assert second.status_code == 409
    assert _count(admin_conn, "app.pending_actions") == 1


def test_prepare_void_unknown_proforma_is_404(client, auth_headers, clean_phase2_data):
    headers = auth_headers("sales_tehran")
    response = client.post(
        "/api/v1/proformas/999999/void-draft", json={}, headers=headers
    )
    assert response.status_code == 404


def test_expired_and_cancelled_actions_are_rejected_with_409(
    client, auth_headers, admin_conn, clean_phase2_data
):
    headers = auth_headers("sales_tehran")

    expired_preview = _prepare(client, headers).json()
    expired_token = expired_preview["confirmation_token"]
    admin_conn.execute(
        """
        UPDATE app.pending_actions
        SET expires_at = now() - interval '1 minute'
        WHERE confirmation_token = %s::uuid
        """,
        (expired_token,),
    )
    expired_confirm = _confirm(client, headers, expired_token)
    assert expired_confirm.status_code == 409
    assert "expired" in expired_confirm.json()["detail"].lower()
    expired_row = admin_conn.execute(
        """
        SELECT status, invalidation_reason
        FROM app.pending_actions
        WHERE confirmation_token = %s::uuid
        """,
        (expired_token,),
    ).fetchone()
    assert expired_row["status"] == "expired"
    assert expired_row["invalidation_reason"] is not None

    cancelled_preview = _prepare(client, headers).json()
    cancelled_token = cancelled_preview["confirmation_token"]
    admin_conn.execute(
        """
        UPDATE app.pending_actions
        SET status = 'cancelled'
        WHERE confirmation_token = %s::uuid
        """,
        (cancelled_token,),
    )
    cancelled_confirm = _confirm(client, headers, cancelled_token)
    assert cancelled_confirm.status_code == 409
    assert "cancelled" in cancelled_confirm.json()["detail"].lower()

    assert _count(admin_conn, "app.proformas") == 0
    assert _count(admin_conn, "app.proforma_audit_log") == 0
