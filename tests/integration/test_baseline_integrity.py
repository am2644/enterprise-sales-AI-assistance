import psycopg
from psycopg.rows import dict_row

DECEMBER_SALES_SQL = """
    SELECT sum(qty * unit_rial * (100 - discount_pct) / 100)::bigint AS december_sales_rial
    FROM source.invoices
    JOIN source.lines ON invoice_id = id
    WHERE status = 'posted'
      AND issued >= DATE '2026-12-01'
      AND issued < DATE '2027-01-01'
"""


def _assert_baseline(conn) -> None:
    assert conn.execute("SELECT count(*) AS n FROM source.invoices").fetchone()["n"] == 6000
    assert conn.execute("SELECT count(*) AS n FROM source.lines").fetchone()["n"] == 12000
    assert conn.execute("SELECT count(*) AS n FROM source.payments").fetchone()["n"] == 5577
    december_sales = conn.execute(DECEMBER_SALES_SQL).fetchone()["december_sales_rial"]
    assert december_sales == 99_160_900_000


def test_check_sql_baseline_is_preserved(admin_conn):
    _assert_baseline(admin_conn)


def test_erp_app_sees_identical_baseline(app_dsn):
    with psycopg.connect(app_dsn, row_factory=dict_row) as conn:
        _assert_baseline(conn)
