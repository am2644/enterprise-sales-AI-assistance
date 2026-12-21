from datetime import date

TEHRAN = "تهران"
WINDOW_START = date(2026, 10, 3)
WINDOW_END = date(2026, 12, 31)


def _active_count(
    admin_conn, *, branch: str, start: date, end: date, status: str = "posted"
) -> int:
    row = admin_conn.execute(
        """
        SELECT count(DISTINCT i.customer_id) AS n
        FROM source.invoices i
        JOIN source.customers c ON c.id = i.customer_id
        WHERE c.branch = %(branch)s
          AND i.issued BETWEEN %(start)s AND %(end)s
          AND i.status = %(status)s
        """,
        {"branch": branch, "start": start, "end": end, "status": status},
    ).fetchone()
    return row["n"]


def test_active_customers_uses_exact_90_day_window(client, auth_headers, admin_conn):
    exact = _active_count(
        admin_conn, branch=TEHRAN, start=WINDOW_START, end=WINDOW_END
    )
    wider = _active_count(
        admin_conn, branch=TEHRAN, start=date(2026, 10, 2), end=WINDOW_END
    )
    assert exact == 65
    assert wider == exact + 1

    response = client.get(
        "/api/v1/reports/active-customers", headers=auth_headers("sales_tehran")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["active_customers"] == exact
    assert body["active_customers"] == 65
    assert body["window_start"] == "2026-10-03"
    assert body["window_end"] == "2026-12-31"
    assert body["metadata"]["as_of_date"] == "2026-12-31"
    assert body["metadata"]["policy_refs"] == ["CRM-01"]

    # Customer 113 has a posted invoice on 2026-10-02 (outside the window)
    # and none inside [2026-10-03, 2026-12-31], so they must not be counted.
    boundary_customer = admin_conn.execute(
        """
        SELECT count(*) FILTER (WHERE issued = DATE '2026-10-02') AS on_excluded_day,
               count(*) FILTER (
                   WHERE issued BETWEEN DATE '2026-10-03' AND DATE '2026-12-31'
               ) AS inside_window
        FROM source.invoices
        WHERE customer_id = 113 AND status = 'posted'
        """
    ).fetchone()
    assert boundary_customer["on_excluded_day"] >= 1
    assert boundary_customer["inside_window"] == 0


def test_active_customers_excludes_void_invoices(client, auth_headers, admin_conn):
    posted_only = _active_count(
        admin_conn, branch=TEHRAN, start=WINDOW_START, end=WINDOW_END
    )
    any_status_count = admin_conn.execute(
        """
        SELECT count(DISTINCT i.customer_id) AS n
        FROM source.invoices i
        JOIN source.customers c ON c.id = i.customer_id
        WHERE c.branch = %(branch)s
          AND i.issued BETWEEN %(start)s AND %(end)s
        """,
        {"branch": TEHRAN, "start": WINDOW_START, "end": WINDOW_END},
    ).fetchone()["n"]
    void_only_customers = admin_conn.execute(
        """
        SELECT count(*) AS n FROM (
            SELECT i.customer_id
            FROM source.invoices i
            JOIN source.customers c ON c.id = i.customer_id
            WHERE c.branch = %(branch)s
              AND i.issued BETWEEN %(start)s AND %(end)s
            GROUP BY i.customer_id
            HAVING bool_and(i.status = 'void')
        ) void_only
        """,
        {"branch": TEHRAN, "start": WINDOW_START, "end": WINDOW_END},
    ).fetchone()["n"]
    assert void_only_customers == 1
    assert any_status_count == posted_only + 1

    body = client.get(
        "/api/v1/reports/active-customers", headers=auth_headers("sales_tehran")
    ).json()
    assert body["active_customers"] == posted_only


def test_active_customers_respects_custom_as_of_date(client, auth_headers, admin_conn):
    as_of = date(2026, 11, 30)
    window_start = date(2026, 9, 2)
    expected = _active_count(
        admin_conn, branch=TEHRAN, start=window_start, end=as_of
    )
    response = client.get(
        "/api/v1/reports/active-customers",
        params={"as_of_date": as_of.isoformat()},
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["active_customers"] == expected
    assert body["window_start"] == "2026-09-02"
    assert body["window_end"] == "2026-11-30"
    assert body["metadata"]["as_of_date"] == "2026-11-30"
