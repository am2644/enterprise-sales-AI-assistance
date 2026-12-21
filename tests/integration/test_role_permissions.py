import psycopg
import pytest
from sqlalchemy import text

from app.core.db import engine

SOURCE_TABLES = ["customers", "services", "invoices", "lines", "payments"]


def _privilege(admin_conn, table: str, privilege: str) -> bool:
    row = admin_conn.execute(
        "SELECT has_table_privilege('erp_app', %s, %s) AS allowed",
        (table, privilege),
    ).fetchone()
    return bool(row["allowed"])


def test_erp_app_has_select_only_on_source_tables(admin_conn):
    for table in SOURCE_TABLES:
        qualified = f"source.{table}"
        assert _privilege(admin_conn, qualified, "SELECT") is True
        assert _privilege(admin_conn, qualified, "INSERT") is False
        assert _privilege(admin_conn, qualified, "UPDATE") is False
        assert _privilege(admin_conn, qualified, "DELETE") is False
        assert _privilege(admin_conn, qualified, "TRUNCATE") is False


def test_erp_app_has_no_delete_privilege_on_app_users(admin_conn):
    assert _privilege(admin_conn, "app.users", "SELECT") is True
    assert _privilege(admin_conn, "app.users", "INSERT") is True
    assert _privilege(admin_conn, "app.users", "UPDATE") is True
    assert _privilege(admin_conn, "app.users", "DELETE") is False


def test_erp_app_role_is_least_privileged(admin_conn):
    row = admin_conn.execute(
        """
        SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls
        FROM pg_roles
        WHERE rolname = 'erp_app'
        """
    ).fetchone()
    assert row is not None
    assert row["rolsuper"] is False
    assert row["rolcreatedb"] is False
    assert row["rolcreaterole"] is False
    assert row["rolreplication"] is False
    assert row["rolbypassrls"] is False


@pytest.mark.parametrize(
    "statement",
    [
        (
            "INSERT INTO source.invoices (id, customer_id, issued, due, status) "
            "VALUES (999999, 1, DATE '2026-01-01', DATE '2026-01-31', 'posted')"
        ),
        "UPDATE source.invoices SET status = 'void' WHERE id = 1",
        "DELETE FROM source.invoices WHERE id = 1",
        (
            "INSERT INTO source.lines (invoice_id, service_id, qty, unit_rial, discount_pct) "
            "VALUES (1, 1, 1, 100, 0)"
        ),
        "UPDATE source.customers SET name = 'x' WHERE id = 1",
        "DELETE FROM source.payments WHERE id = 1",
        "UPDATE source.invoices SET issued = DATE '2026-01-01' WHERE id = 1",
    ],
)
def test_erp_app_cannot_write_source_data(app_dsn, statement):
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)


def test_erp_app_cannot_delete_app_users(app_dsn):
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM app.users WHERE username = 'sales_tehran'")


def test_erp_app_cannot_create_objects_or_roles(app_dsn):
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE TABLE app.intrusion (id int)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE TABLE source.intrusion (id int)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE ROLE intrusion")


def test_erp_app_can_read_source_and_app_data(app_dsn):
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM source.invoices").fetchone()[0] == 6000
        assert conn.execute("SELECT count(*) FROM app.users").fetchone()[0] == 3
        tehran_users = conn.execute(
            "SELECT count(*) FROM app.users WHERE branch = 'تهران'"
        ).fetchone()[0]
        assert tehran_users == 2


def test_runtime_sqlalchemy_engine_connects_as_erp_app():
    with engine.connect() as conn:
        assert conn.execute(text("SELECT current_user")).scalar_one() == "erp_app"
