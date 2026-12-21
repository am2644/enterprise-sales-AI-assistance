CONTROL_DRAFT = {
    "customer_id": 1,
    "service_id": 1,
    "users_count": 5,
    "months_count": 2,
    "discount_pct": 10,
}


def _prepare(client, headers, body=None, **overrides):
    payload = {**(body if body is not None else CONTROL_DRAFT), **overrides}
    return client.post("/api/v1/proformas/drafts", json=payload, headers=headers)


def _confirm(client, headers, token):
    return client.post(f"/api/v1/proformas/actions/{token}/confirm", headers=headers)


def _make_tehran_proforma(client, headers) -> dict:
    preview = _prepare(client, headers).json()
    confirmed = _confirm(client, headers, preview["confirmation_token"])
    assert confirmed.status_code == 200, confirmed.text
    return confirmed.json()["proforma"]


def test_analyst_cannot_prepare_confirm_or_void_but_can_view(
    client, auth_headers, clean_phase2_data
):
    sales = auth_headers("sales_tehran")
    analyst = auth_headers("analyst_tehran")

    preview = _prepare(client, sales).json()
    token = preview["confirmation_token"]

    analyst_prepare = client.post(
        "/api/v1/proformas/drafts", json=CONTROL_DRAFT, headers=analyst
    )
    assert analyst_prepare.status_code == 403

    analyst_confirm = _confirm(client, analyst, token)
    assert analyst_confirm.status_code == 403

    proforma = _make_tehran_proforma(client, sales)
    proforma_id = proforma["id"]

    analyst_void = client.post(
        f"/api/v1/proformas/{proforma_id}/void-draft",
        json={"void_reason": "test"},
        headers=analyst,
    )
    assert analyst_void.status_code == 403

    # Analyst can list and view proformas of their own branch.
    listed = client.get("/api/v1/proformas", headers=analyst)
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    assert listed.json()["items"][0]["id"] == proforma_id
    viewed = client.get(f"/api/v1/proformas/{proforma_id}", headers=analyst)
    assert viewed.status_code == 200
    assert viewed.json()["id"] == proforma_id


def test_sales_tehran_gets_403_for_isfahan_customer(
    client, auth_headers, admin_conn, clean_phase2_data
):
    customer = admin_conn.execute(
        "SELECT id, branch FROM source.customers WHERE id = 2"
    ).fetchone()
    assert customer["branch"] == "اصفهان"

    response = _prepare(client, auth_headers("sales_tehran"), customer_id=2)
    assert response.status_code == 403
    assert "branch" in response.json()["detail"].lower()

    reverse = _prepare(client, auth_headers("sales_isfahan"), customer_id=1)
    assert reverse.status_code == 403
    assert "branch" in reverse.json()["detail"].lower()


def test_sales_isfahan_cannot_confirm_or_void_tehran_actions(
    client, auth_headers, clean_phase2_data
):
    tehran = auth_headers("sales_tehran")
    isfahan = auth_headers("sales_isfahan")

    preview = _prepare(client, tehran).json()
    token = preview["confirmation_token"]

    # Another branch's sales user cannot confirm this pending action.
    cross_confirm = _confirm(client, isfahan, token)
    assert cross_confirm.status_code == 403

    # The pending action is untouched and the owner can still confirm it.
    confirmed = _confirm(client, tehran, token)
    assert confirmed.status_code == 200
    proforma_id = confirmed.json()["proforma"]["id"]

    # Another branch's sales user cannot prepare a void or view the proforma.
    cross_void = client.post(
        f"/api/v1/proformas/{proforma_id}/void-draft", json={}, headers=isfahan
    )
    assert cross_void.status_code == 403
    assert client.get(
        f"/api/v1/proformas/{proforma_id}", headers=isfahan
    ).status_code == 403
    listed = client.get("/api/v1/proformas", headers=isfahan)
    assert listed.status_code == 200
    assert listed.json()["count"] == 0
    assert listed.json()["items"] == []

    # Status recovery is branch-scoped as well.
    cross_status = client.get(
        f"/api/v1/proformas/actions/{token}/status", headers=isfahan
    )
    assert cross_status.status_code == 403


def test_proforma_endpoints_require_authentication(client, clean_phase2_data):
    assert client.post("/api/v1/proformas/drafts", json=CONTROL_DRAFT).status_code == 401
    assert (
        client.post(
            "/api/v1/proformas/actions/00000000-0000-0000-0000-000000000000/confirm"
        ).status_code
        == 401
    )
    assert client.get("/api/v1/proformas").status_code == 401
    assert (
        client.get(
            "/api/v1/proformas/actions/00000000-0000-0000-0000-000000000000/status"
        ).status_code
        == 401
    )
    assert client.post("/api/v1/proformas/1/void-draft", json={}).status_code == 401
