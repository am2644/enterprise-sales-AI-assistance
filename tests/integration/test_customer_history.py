from datetime import timedelta

TEHRAN = "تهران"
ISFAHAN = "اصفهان"
FULL_RANGE = {"start_date": "2025-01-01", "end_date": "2026-12-31"}
FUTURE_RANGE = {"start_date": "2027-01-01", "end_date": "2027-01-31"}

LINE_KEYS = {
    "issued",
    "invoice_id",
    "service_id",
    "service_name",
    "qty",
    "unit_rial",
    "discount_pct",
    "net_amount_rial",
}


def test_tehran_customer_1_purchase_history(client, auth_headers, admin_conn):
    response = client.get(
        "/api/v1/reports/customer-history/1",
        params=FULL_RANGE,
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["customer_id"] == 1
    assert body["customer_name"] == "آریا گستر"
    assert body["metadata"]["branch"] == TEHRAN
    assert body["metadata"]["policy_refs"] == ["FIN-01"]
    assert body["metadata"]["period"] == FULL_RANGE

    lines = body["lines"]
    assert lines
    assert all(set(line) == LINE_KEYS for line in lines)

    void_ids = {
        row["id"]
        for row in admin_conn.execute(
            "SELECT id FROM source.invoices WHERE customer_id = 1 AND status = 'void'"
        ).fetchall()
    }
    posted_ids = {
        row["id"]
        for row in admin_conn.execute(
            "SELECT id FROM source.invoices WHERE customer_id = 1 AND status = 'posted'"
        ).fetchall()
    }
    assert void_ids
    returned_invoice_ids = {line["invoice_id"] for line in lines}
    assert returned_invoice_ids.isdisjoint(void_ids)
    assert returned_invoice_ids == posted_ids
    assert len(lines) == len(posted_ids) * 2

    for line in lines:
        assert line["service_name"]
        assert line["qty"] > 0
        assert 0 <= line["discount_pct"] <= 100
        expected_net = (
            line["qty"] * line["unit_rial"] * (100 - line["discount_pct"])
        ) // 100
        assert line["net_amount_rial"] == expected_net

    order_keys = [
        (line["issued"], line["invoice_id"], line["service_id"]) for line in lines
    ]
    assert order_keys == sorted(order_keys)


def test_customer_history_range_is_inclusive(client, auth_headers, admin_conn):
    first_invoice = admin_conn.execute(
        """
        SELECT id, issued
        FROM source.invoices
        WHERE customer_id = 1 AND status = 'posted'
        ORDER BY issued, id
        LIMIT 1
        """
    ).fetchone()
    first_date = first_invoice["issued"].isoformat()
    day_before = (first_invoice["issued"] - timedelta(days=1)).isoformat()
    headers = auth_headers("sales_tehran")

    on_first_day = client.get(
        "/api/v1/reports/customer-history/1",
        params={"start_date": first_date, "end_date": first_date},
        headers=headers,
    )
    assert on_first_day.status_code == 200
    lines = on_first_day.json()["lines"]
    assert lines
    assert all(line["issued"] == first_date for line in lines)
    assert any(line["invoice_id"] == first_invoice["id"] for line in lines)

    before = client.get(
        "/api/v1/reports/customer-history/1",
        params={"start_date": day_before, "end_date": day_before},
        headers=headers,
    )
    assert before.status_code == 200
    assert before.json()["lines"] == []

    invalid = client.get(
        "/api/v1/reports/customer-history/1",
        params={"start_date": first_date, "end_date": day_before},
        headers=headers,
    )
    assert invalid.status_code == 422


def test_isfahan_sales_can_read_isfahan_customer_2_history(client, auth_headers):
    response = client.get(
        "/api/v1/reports/customer-history/2",
        params=FULL_RANGE,
        headers=auth_headers("sales_isfahan"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["customer_id"] == 2
    assert body["customer_name"] == "آریا صنعت"
    assert body["metadata"]["branch"] == ISFAHAN
    assert body["lines"]
    assert len(body["lines"]) == 40


def test_tehran_sales_gets_403_for_isfahan_customer(client, auth_headers, admin_conn):
    customer = admin_conn.execute(
        "SELECT id, name, branch FROM source.customers WHERE id = 2"
    ).fetchone()
    assert customer["branch"] == ISFAHAN
    response = client.get(
        "/api/v1/reports/customer-history/2",
        params=FULL_RANGE,
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 403
    assert "branch" in response.json()["detail"].lower()


def test_isfahan_sales_gets_403_for_tehran_customer_1(client, auth_headers, admin_conn):
    customer = admin_conn.execute(
        "SELECT id, name, branch FROM source.customers WHERE id = 1"
    ).fetchone()
    assert customer["name"] == "آریا گستر"
    assert customer["branch"] == TEHRAN
    response = client.get(
        "/api/v1/reports/customer-history/1",
        params=FULL_RANGE,
        headers=auth_headers("sales_isfahan"),
    )
    assert response.status_code == 403
    assert "branch" in response.json()["detail"].lower()


def test_tehran_analyst_is_also_branch_scoped(client, auth_headers):
    response = client.get(
        "/api/v1/reports/customer-history/2",
        params=FULL_RANGE,
        headers=auth_headers("analyst_tehran"),
    )
    assert response.status_code == 403


def test_nonexistent_customer_is_404_not_403(client, auth_headers):
    for username in ("sales_tehran", "sales_isfahan"):
        response = client.get(
            "/api/v1/reports/customer-history/999999",
            params=FULL_RANGE,
            headers=auth_headers(username),
        )
        assert response.status_code == 404


def test_in_branch_customer_with_no_invoices_in_range_returns_empty_history(
    client, auth_headers
):
    response = client.get(
        "/api/v1/reports/customer-history/1",
        params=FUTURE_RANGE,
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["lines"] == []
    assert body["metadata"]["branch"] == TEHRAN
