from datetime import date, timedelta

TEHRAN = "تهران"
AS_OF = date(2026, 12, 31)


def _overdue_total(
    admin_conn,
    *,
    branch: str,
    due_before: date,
    payments_until: date,
    due_inclusive: bool = False,
    customer_id: int | None = None,
) -> int:
    due_operator = "<=" if due_inclusive else "<"
    customer_clause = "AND i.customer_id = %(customer_id)s" if customer_id is not None else ""
    params: dict = {
        "branch": branch,
        "due_before": due_before,
        "payments_until": payments_until,
    }
    if customer_id is not None:
        params["customer_id"] = customer_id
    sql = f"""
        WITH invoice_totals AS (
            SELECT i.id AS invoice_id,
                   SUM((l.qty * l.unit_rial * (100 - l.discount_pct)) / 100) AS net_rial
            FROM source.invoices i
            JOIN source.lines l ON l.invoice_id = i.id
            JOIN source.customers c ON c.id = i.customer_id
            WHERE i.status = 'posted'
              AND c.branch = %(branch)s
              AND i.due {due_operator} %(due_before)s
              {customer_clause}
            GROUP BY i.id
        ),
        invoice_payments AS (
            SELECT p.invoice_id, SUM(p.amount_rial) AS paid_rial
            FROM source.payments p
            WHERE p.paid_on <= %(payments_until)s
            GROUP BY p.invoice_id
        )
        SELECT COALESCE(
            SUM(it.net_rial - COALESCE(ip.paid_rial, 0)), 0
        )::bigint AS total
        FROM invoice_totals it
        LEFT JOIN invoice_payments ip ON ip.invoice_id = it.invoice_id
        WHERE it.net_rial - COALESCE(ip.paid_rial, 0) > 0
    """
    return admin_conn.execute(sql, params).fetchone()["total"]


def _positive_balance_invoices_due_on(admin_conn, *, branch: str, due: date) -> list[dict]:
    sql = """
        WITH invoice_totals AS (
            SELECT i.id AS invoice_id,
                   i.customer_id,
                   SUM((l.qty * l.unit_rial * (100 - l.discount_pct)) / 100) AS net_rial
            FROM source.invoices i
            JOIN source.lines l ON l.invoice_id = i.id
            JOIN source.customers c ON c.id = i.customer_id
            WHERE i.status = 'posted'
              AND c.branch = %(branch)s
              AND i.due = %(due)s
            GROUP BY i.id, i.customer_id
        ),
        invoice_payments AS (
            SELECT p.invoice_id, SUM(p.amount_rial) AS paid_rial
            FROM source.payments p
            WHERE p.paid_on <= %(payments_until)s
            GROUP BY p.invoice_id
        )
        SELECT it.invoice_id,
               it.customer_id,
               (it.net_rial - COALESCE(ip.paid_rial, 0))::bigint AS balance_rial
        FROM invoice_totals it
        LEFT JOIN invoice_payments ip ON ip.invoice_id = it.invoice_id
        WHERE it.net_rial - COALESCE(ip.paid_rial, 0) > 0
        ORDER BY it.customer_id, it.invoice_id
    """
    return admin_conn.execute(
        sql, {"branch": branch, "due": due, "payments_until": AS_OF}
    ).fetchall()


def test_due_date_equal_to_as_of_is_not_overdue(client, auth_headers, admin_conn):
    strict_total = _overdue_total(
        admin_conn, branch=TEHRAN, due_before=AS_OF, payments_until=AS_OF
    )
    inclusive_total = _overdue_total(
        admin_conn,
        branch=TEHRAN,
        due_before=AS_OF,
        payments_until=AS_OF,
        due_inclusive=True,
    )
    assert inclusive_total > strict_total

    response = client.get(
        "/api/v1/reports/overdue-customers", headers=auth_headers("sales_tehran")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total_overdue_rial"] == strict_total
    assert body["total_overdue_rial"] < inclusive_total

    boundary_invoices = _positive_balance_invoices_due_on(
        admin_conn, branch=TEHRAN, due=AS_OF
    )
    assert boundary_invoices
    api_by_customer = {item["customer_id"]: item["overdue_rial"] for item in body["customers"]}
    for invoice in boundary_invoices:
        customer_id = invoice["customer_id"]
        customer_strict = _overdue_total(
            admin_conn,
            branch=TEHRAN,
            due_before=AS_OF,
            payments_until=AS_OF,
            customer_id=customer_id,
        )
        customer_inclusive = _overdue_total(
            admin_conn,
            branch=TEHRAN,
            due_before=AS_OF,
            payments_until=AS_OF,
            due_inclusive=True,
            customer_id=customer_id,
        )
        assert customer_inclusive > customer_strict
        assert api_by_customer.get(customer_id, 0) == customer_strict
        assert api_by_customer.get(customer_id, 0) != customer_inclusive

    # Known boundary invoices: due 2026-12-31, positive balances, Tehran customers.
    boundary_ids = {invoice["invoice_id"] for invoice in boundary_invoices}
    assert {5750, 5754} <= boundary_ids
    assert api_by_customer.get(117, 0) == _overdue_total(
        admin_conn, branch=TEHRAN, due_before=AS_OF, payments_until=AS_OF, customer_id=117
    )
    assert api_by_customer.get(281, 0) == _overdue_total(
        admin_conn, branch=TEHRAN, due_before=AS_OF, payments_until=AS_OF, customer_id=281
    )


def test_due_date_day_before_as_of_is_included(client, auth_headers, admin_conn):
    due_day = AS_OF - timedelta(days=1)
    due_invoices = _positive_balance_invoices_due_on(admin_conn, branch=TEHRAN, due=due_day)
    assert due_invoices

    response = client.get(
        "/api/v1/reports/overdue-customers", headers=auth_headers("sales_tehran")
    )
    assert response.status_code == 200
    api_by_customer = {
        item["customer_id"]: item["overdue_rial"] for item in response.json()["customers"]
    }

    for invoice in due_invoices:
        customer_id = invoice["customer_id"]
        strict = _overdue_total(
            admin_conn,
            branch=TEHRAN,
            due_before=AS_OF,
            payments_until=AS_OF,
            customer_id=customer_id,
        )
        excluding_due_day = _overdue_total(
            admin_conn,
            branch=TEHRAN,
            due_before=due_day,
            payments_until=AS_OF,
            customer_id=customer_id,
        )
        assert strict > excluding_due_day
        assert api_by_customer.get(customer_id, 0) == strict

    # Invoice 5740: customer 121, due 2026-12-30, balance 967,100,000 rial.
    assert {5740} <= {invoice["invoice_id"] for invoice in due_invoices}
    assert api_by_customer[121] >= 967_100_000


def test_payments_after_as_of_are_not_counted(client, auth_headers, admin_conn):
    earlier_as_of = date(2026, 11, 30)
    expected_with_cutoff = _overdue_total(
        admin_conn, branch=TEHRAN, due_before=earlier_as_of, payments_until=earlier_as_of
    )
    expected_ignoring_cutoff = _overdue_total(
        admin_conn, branch=TEHRAN, due_before=earlier_as_of, payments_until=AS_OF
    )
    assert expected_with_cutoff != expected_ignoring_cutoff

    response = client.get(
        "/api/v1/reports/overdue-customers",
        params={"as_of_date": earlier_as_of.isoformat()},
        headers=auth_headers("sales_tehran"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["as_of_date"] == "2026-11-30"
    assert body["metadata"]["as_of_date"] == "2026-11-30"
    assert body["total_overdue_rial"] == expected_with_cutoff
    assert body["total_overdue_rial"] != expected_ignoring_cutoff
