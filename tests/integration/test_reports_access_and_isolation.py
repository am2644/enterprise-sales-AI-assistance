import pytest

from app.reports.calculations import ZERO_BASELINE_NOTE

TEHRAN = "تهران"
ISFAHAN = "اصفهان"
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

EXPECTED_POLICY_REFS = {
    "/api/v1/reports/net-sales": ["FIN-01"],
    "/api/v1/reports/top-services": ["FIN-01"],
    "/api/v1/reports/overdue-customers": ["FIN-02"],
    "/api/v1/reports/active-customers": ["CRM-01"],
    "/api/v1/reports/monthly-comparison": ["FIN-01"],
    "/api/v1/reports/customer-history/1": ["FIN-01"],
}


@pytest.mark.parametrize("path,params", REPORT_CALLS)
def test_analyst_and_sales_tehran_get_identical_responses(client, auth_headers, path, params):
    sales = client.get(path, params=params, headers=auth_headers("sales_tehran"))
    analyst = client.get(path, params=params, headers=auth_headers("analyst_tehran"))
    assert sales.status_code == 200
    assert analyst.status_code == 200
    assert sales.json() == analyst.json()


@pytest.mark.parametrize("path,params", REPORT_CALLS)
def test_every_report_includes_required_metadata(client, auth_headers, path, params):
    response = client.get(path, params=params, headers=auth_headers("sales_tehran"))
    assert response.status_code == 200
    metadata = response.json()["metadata"]
    assert metadata["branch"] == TEHRAN
    assert metadata["currency"] == "IRR"
    assert metadata["policy_refs"] == EXPECTED_POLICY_REFS[path]
    if path == "/api/v1/reports/monthly-comparison":
        assert metadata["period"] == {"month_1": "2026-11", "month_2": "2026-12"}
    elif path in ("/api/v1/reports/overdue-customers", "/api/v1/reports/active-customers"):
        assert metadata["as_of_date"] == "2026-12-31"
    else:
        assert metadata["period"] == params


def test_net_sales_december_tehran_exact(client, auth_headers):
    response = client.get(
        "/api/v1/reports/net-sales", params=DEC_RANGE, headers=auth_headers("sales_tehran")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["net_sales_rial"] == 20_147_930_000
    assert body["service_id"] is None
    assert body["metadata"]["branch"] == TEHRAN


def test_net_sales_december_isfahan_exact(client, auth_headers):
    response = client.get(
        "/api/v1/reports/net-sales", params=DEC_RANGE, headers=auth_headers("sales_isfahan")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["net_sales_rial"] == 21_091_850_000
    assert body["metadata"]["branch"] == ISFAHAN


def test_net_sales_matches_direct_sql_and_company_total(client, auth_headers, admin_conn):
    rows = admin_conn.execute(
        """
        SELECT c.branch,
               COALESCE(
                   SUM((l.qty * l.unit_rial * (100 - l.discount_pct)) / 100), 0
               )::bigint AS total
        FROM source.invoices i
        JOIN source.lines l ON l.invoice_id = i.id
        JOIN source.customers c ON c.id = i.customer_id
        WHERE i.status = 'posted'
          AND i.issued BETWEEN DATE '2026-12-01' AND DATE '2026-12-31'
        GROUP BY c.branch
        """
    ).fetchall()
    by_branch = {row["branch"]: row["total"] for row in rows}
    assert sum(by_branch.values()) == 99_160_900_000
    for username, branch in [("sales_tehran", TEHRAN), ("sales_isfahan", ISFAHAN)]:
        response = client.get(
            "/api/v1/reports/net-sales", params=DEC_RANGE, headers=auth_headers(username)
        )
        assert response.status_code == 200
        assert response.json()["net_sales_rial"] == by_branch[branch]


def test_net_sales_service_filter(client, auth_headers):
    tehran = client.get(
        "/api/v1/reports/net-sales",
        params={**DEC_RANGE, "service_id": 5},
        headers=auth_headers("sales_tehran"),
    )
    assert tehran.status_code == 200
    assert tehran.json()["net_sales_rial"] == 7_927_750_000
    assert tehran.json()["service_id"] == 5

    isfahan = client.get(
        "/api/v1/reports/net-sales",
        params={**DEC_RANGE, "service_id": 5},
        headers=auth_headers("sales_isfahan"),
    )
    assert isfahan.status_code == 200
    assert isfahan.json()["net_sales_rial"] == 7_324_500_000

    # Service 8 exists but has no sales rows at all: a valid filter yielding zero.
    no_sales = client.get(
        "/api/v1/reports/net-sales",
        params={**DEC_RANGE, "service_id": 8},
        headers=auth_headers("sales_tehran"),
    )
    assert no_sales.status_code == 200
    assert no_sales.json()["net_sales_rial"] == 0


def test_net_sales_distinguishes_zero_sales_from_invalid_filters(client, auth_headers):
    headers = auth_headers("sales_tehran")
    future_range = {"start_date": "2027-01-01", "end_date": "2027-01-31"}

    zero = client.get("/api/v1/reports/net-sales", params=future_range, headers=headers)
    assert zero.status_code == 200
    assert zero.json()["net_sales_rial"] == 0
    assert zero.json()["metadata"]["policy_refs"] == ["FIN-01"]

    reversed_range = client.get(
        "/api/v1/reports/net-sales",
        params={"start_date": "2026-12-31", "end_date": "2026-12-01"},
        headers=headers,
    )
    assert reversed_range.status_code == 422

    missing_end = client.get(
        "/api/v1/reports/net-sales",
        params={"start_date": "2026-12-01"},
        headers=headers,
    )
    assert missing_end.status_code == 422

    unknown_service = client.get(
        "/api/v1/reports/net-sales",
        params={**DEC_RANGE, "service_id": 999},
        headers=headers,
    )
    assert unknown_service.status_code == 404


def test_top_services_december_tehran_exact(client, auth_headers):
    response = client.get(
        "/api/v1/reports/top-services", params=DEC_RANGE, headers=auth_headers("sales_tehran")
    )
    assert response.status_code == 200
    assert [
        (item["rank"], item["service_id"], item["service_name"], item["net_sales_rial"])
        for item in response.json()["items"]
    ] == [
        (1, 5, "پشتیبانی ویژه", 7_927_750_000),
        (2, 6, "انتقال داده", 4_841_600_000),
        (3, 3, "استقرار سامانه", 4_063_000_000),
    ]


def test_top_services_december_isfahan_exact(client, auth_headers):
    response = client.get(
        "/api/v1/reports/top-services", params=DEC_RANGE, headers=auth_headers("sales_isfahan")
    )
    assert response.status_code == 200
    assert [
        (item["rank"], item["service_id"], item["service_name"], item["net_sales_rial"])
        for item in response.json()["items"]
    ] == [
        (1, 3, "استقرار سامانه", 7_373_750_000),
        (2, 5, "پشتیبانی ویژه", 7_324_500_000),
        (3, 6, "انتقال داده", 3_794_400_000),
    ]


def test_top_services_are_ranked_and_limited_to_three(client, auth_headers):
    for username in ("sales_tehran", "sales_isfahan"):
        items = client.get(
            "/api/v1/reports/top-services",
            params=DEC_RANGE,
            headers=auth_headers(username),
        ).json()["items"]
        assert len(items) == 3
        assert [item["rank"] for item in items] == [1, 2, 3]
        sort_keys = [(-item["net_sales_rial"], item["service_id"]) for item in items]
        assert sort_keys == sorted(sort_keys)


def test_top_services_zero_sales_range_returns_empty_items(client, auth_headers):
    response = client.get(
        "/api/v1/reports/top-services",
        params={"start_date": "2027-01-01", "end_date": "2027-01-31"},
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_overdue_customers_tehran(client, auth_headers, admin_conn):
    response = client.get(
        "/api/v1/reports/overdue-customers", headers=auth_headers("sales_tehran")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["as_of_date"] == "2026-12-31"
    assert body["total_overdue_rial"] == 207_427_499_500
    customers = body["customers"]
    assert len(customers) == 74
    assert sum(item["overdue_rial"] for item in customers) == body["total_overdue_rial"]
    assert all(item["overdue_rial"] > 0 for item in customers)
    assert all(item["overdue_invoice_count"] >= 1 for item in customers)
    order_keys = [(-item["overdue_rial"], item["customer_id"]) for item in customers]
    assert order_keys == sorted(order_keys)
    assert customers[0] == {
        "customer_id": 177,
        "customer_name": "پردازش بهار 4",
        "overdue_rial": 5_639_044_000,
        "overdue_invoice_count": 13,
    }
    assert customers[1]["customer_id"] == 5
    assert customers[1]["overdue_rial"] == 5_623_102_500

    tehran_ids = {
        row["id"]
        for row in admin_conn.execute(
            "SELECT id FROM source.customers WHERE branch = %s", (TEHRAN,)
        ).fetchall()
    }
    assert {item["customer_id"] for item in customers} <= tehran_ids


def test_overdue_customers_isfahan_has_zero_tehran_customers(
    client, auth_headers, admin_conn
):
    response = client.get(
        "/api/v1/reports/overdue-customers", headers=auth_headers("sales_isfahan")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total_overdue_rial"] == 206_770_936_000
    customers = body["customers"]
    assert len(customers) == 74
    isfahan_ids = {
        row["id"]
        for row in admin_conn.execute(
            "SELECT id FROM source.customers WHERE branch = %s", (ISFAHAN,)
        ).fetchall()
    }
    tehran_ids = {
        row["id"]
        for row in admin_conn.execute(
            "SELECT id FROM source.customers WHERE branch = %s", (TEHRAN,)
        ).fetchall()
    }
    returned_ids = {item["customer_id"] for item in customers}
    assert returned_ids <= isfahan_ids
    assert returned_ids.isdisjoint(tehran_ids)
    assert all(item["overdue_rial"] > 0 for item in customers)
    assert sum(item["overdue_rial"] for item in customers) == body["total_overdue_rial"]


def test_active_customers_tehran_and_isfahan(client, auth_headers):
    tehran = client.get("/api/v1/reports/active-customers", headers=auth_headers("sales_tehran"))
    assert tehran.status_code == 200
    assert tehran.json()["active_customers"] == 65
    assert tehran.json()["window_start"] == "2026-10-03"
    assert tehran.json()["window_end"] == "2026-12-31"

    isfahan = client.get("/api/v1/reports/active-customers", headers=auth_headers("sales_isfahan"))
    assert isfahan.status_code == 200
    assert isfahan.json()["active_customers"] == 66
    assert isfahan.json()["window_start"] == "2026-10-03"
    assert isfahan.json()["window_end"] == "2026-12-31"


def test_monthly_comparison_tehran_default_november_to_december(client, auth_headers):
    response = client.get(
        "/api/v1/reports/monthly-comparison", headers=auth_headers("sales_tehran")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["month_1"] == "2026-11"
    assert body["month_2"] == "2026-12"
    assert body["month_1_sales_rial"] == 22_527_250_000
    assert body["month_2_sales_rial"] == 20_147_930_000
    assert body["change_rial"] == -2_379_320_000
    assert body["change_pct"] == -10.56
    assert body["change_pct_note"] is None


def test_monthly_comparison_isfahan_default_november_to_december(client, auth_headers):
    response = client.get(
        "/api/v1/reports/monthly-comparison", headers=auth_headers("sales_isfahan")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["month_1_sales_rial"] == 22_627_980_000
    assert body["month_2_sales_rial"] == 21_091_850_000
    assert body["change_rial"] == -1_536_130_000
    assert body["change_pct"] == -6.79
    assert body["change_pct_note"] is None


def test_monthly_comparison_zero_baseline_explained_in_persian(client, auth_headers):
    response = client.get(
        "/api/v1/reports/monthly-comparison",
        params={"month_1": "2024-01", "month_2": "2026-12"},
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["month_1_sales_rial"] == 0
    assert body["month_2_sales_rial"] == 20_147_930_000
    assert body["change_rial"] == 20_147_930_000
    assert body["change_pct"] is None
    assert body["change_pct_note"] == ZERO_BASELINE_NOTE
    assert "صفر" in body["change_pct_note"]


def test_monthly_comparison_explicit_months_matches_sql(client, auth_headers, admin_conn):
    response = client.get(
        "/api/v1/reports/monthly-comparison",
        params={"month_1": "2026-10", "month_2": "2026-11"},
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["metadata"]["period"] == {"month_1": "2026-10", "month_2": "2026-11"}
    for field, start, end in [
        ("month_1_sales_rial", "2026-10-01", "2026-10-31"),
        ("month_2_sales_rial", "2026-11-01", "2026-11-30"),
    ]:
        expected = admin_conn.execute(
            """
            SELECT COALESCE(
                SUM((l.qty * l.unit_rial * (100 - l.discount_pct)) / 100), 0
            )::bigint AS total
            FROM source.invoices i
            JOIN source.lines l ON l.invoice_id = i.id
            JOIN source.customers c ON c.id = i.customer_id
            WHERE i.status = 'posted'
              AND c.branch = 'تهران'
              AND i.issued BETWEEN %s AND %s
            """,
            (start, end),
        ).fetchone()["total"]
        assert body[field] == expected


@pytest.mark.parametrize("month", ["2026-13", "2026-00", "2026-1", "bad", "2026/12"])
def test_monthly_comparison_rejects_invalid_month_format(client, auth_headers, month):
    response = client.get(
        "/api/v1/reports/monthly-comparison",
        params={"month_1": month, "month_2": "2026-12"},
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "path,params",
    [
        ("/api/v1/reports/net-sales", DEC_RANGE),
        ("/api/v1/reports/top-services", DEC_RANGE),
        ("/api/v1/reports/overdue-customers", {}),
        ("/api/v1/reports/active-customers", {}),
        ("/api/v1/reports/monthly-comparison", {}),
    ],
)
def test_isfahan_results_differ_from_tehran(client, auth_headers, path, params):
    tehran = client.get(path, params=params, headers=auth_headers("sales_tehran"))
    isfahan = client.get(path, params=params, headers=auth_headers("sales_isfahan"))
    assert tehran.status_code == 200
    assert isfahan.status_code == 200
    tehran_body = tehran.json()
    isfahan_body = isfahan.json()
    assert tehran_body["metadata"]["branch"] == TEHRAN
    assert isfahan_body["metadata"]["branch"] == ISFAHAN
    tehran_payload = {key: value for key, value in tehran_body.items() if key != "metadata"}
    isfahan_payload = {key: value for key, value in isfahan_body.items() if key != "metadata"}
    assert tehran_payload != isfahan_payload
