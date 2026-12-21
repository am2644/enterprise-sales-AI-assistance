from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.reports.calculations import ServiceSalesRow

# Every report query is scoped by the branch passed in from the verified JWT.
# Branch is always a bound parameter and is never accepted from request input.


@dataclass(frozen=True)
class CustomerRecord:
    id: int
    name: str
    branch: str
    tier: str


@dataclass(frozen=True)
class OverdueRow:
    customer_id: int
    customer_name: str
    overdue_rial: int
    overdue_invoice_count: int


@dataclass(frozen=True)
class HistoryLineRow:
    issued: date
    invoice_id: int
    service_id: int
    service_name: str
    qty: int
    unit_rial: int
    discount_pct: int
    net_amount_rial: int


class ReportsRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def is_service_present(self, service_id: int) -> bool:
        return bool(
            self._session.execute(
                text("SELECT EXISTS (SELECT 1 FROM source.services WHERE id = :service_id)"),
                {"service_id": service_id},
            ).scalar_one()
        )

    def net_sales_rial(
        self,
        *,
        branch: str,
        start_date: date,
        end_date: date,
        service_id: int | None = None,
    ) -> int:
        params: dict[str, Any] = {
            "branch": branch,
            "start_date": start_date,
            "end_date": end_date,
        }
        service_clause = ""
        if service_id is not None:
            service_clause = " AND l.service_id = :service_id"
            params["service_id"] = service_id
        sql = text(
            f"""
            SELECT COALESCE(
                SUM((l.qty * l.unit_rial * (100 - l.discount_pct)) / 100), 0
            ) AS net_sales_rial
            FROM source.invoices i
            JOIN source.lines l ON l.invoice_id = i.id
            JOIN source.customers c ON c.id = i.customer_id
            WHERE i.status = 'posted'
              AND c.branch = :branch
              AND i.issued BETWEEN :start_date AND :end_date
              {service_clause}
            """
        )
        return int(self._session.execute(sql, params).scalar_one())

    def top_services(
        self,
        *,
        branch: str,
        start_date: date,
        end_date: date,
        limit: int = 3,
    ) -> list[ServiceSalesRow]:
        sql = text(
            """
            SELECT l.service_id,
                   s.name AS service_name,
                   SUM((l.qty * l.unit_rial * (100 - l.discount_pct)) / 100) AS net_sales_rial
            FROM source.invoices i
            JOIN source.lines l ON l.invoice_id = i.id
            JOIN source.customers c ON c.id = i.customer_id
            JOIN source.services s ON s.id = l.service_id
            WHERE i.status = 'posted'
              AND c.branch = :branch
              AND i.issued BETWEEN :start_date AND :end_date
            GROUP BY l.service_id, s.name
            ORDER BY net_sales_rial DESC, l.service_id ASC
            LIMIT :limit
            """
        )
        rows = self._session.execute(
            sql,
            {
                "branch": branch,
                "start_date": start_date,
                "end_date": end_date,
                "limit": limit,
            },
        ).mappings()
        return [
            ServiceSalesRow(
                service_id=int(row["service_id"]),
                service_name=row["service_name"],
                net_sales_rial=int(row["net_sales_rial"]),
            )
            for row in rows
        ]

    def overdue_customers(self, *, branch: str, as_of_date: date) -> list[OverdueRow]:
        sql = text(
            """
            WITH invoice_totals AS (
                SELECT i.id AS invoice_id,
                       i.customer_id,
                       SUM((l.qty * l.unit_rial * (100 - l.discount_pct)) / 100) AS net_rial
                FROM source.invoices i
                JOIN source.lines l ON l.invoice_id = i.id
                JOIN source.customers c ON c.id = i.customer_id
                WHERE i.status = 'posted'
                  AND c.branch = :branch
                  AND i.due < :as_of_date
                GROUP BY i.id
            ),
            invoice_payments AS (
                SELECT p.invoice_id, SUM(p.amount_rial) AS paid_rial
                FROM source.payments p
                WHERE p.paid_on <= :as_of_date
                GROUP BY p.invoice_id
            ),
            open_invoices AS (
                SELECT it.customer_id,
                       it.net_rial - COALESCE(ip.paid_rial, 0) AS balance_rial
                FROM invoice_totals it
                LEFT JOIN invoice_payments ip ON ip.invoice_id = it.invoice_id
            )
            SELECT c.id AS customer_id,
                   c.name AS customer_name,
                   SUM(oi.balance_rial) AS overdue_rial,
                   COUNT(*) AS overdue_invoice_count
            FROM open_invoices oi
            JOIN source.customers c ON c.id = oi.customer_id
            WHERE oi.balance_rial > 0
            GROUP BY c.id, c.name
            ORDER BY overdue_rial DESC, c.id ASC
            """
        )
        rows = self._session.execute(
            sql, {"branch": branch, "as_of_date": as_of_date}
        ).mappings()
        return [
            OverdueRow(
                customer_id=int(row["customer_id"]),
                customer_name=row["customer_name"],
                overdue_rial=int(row["overdue_rial"]),
                overdue_invoice_count=int(row["overdue_invoice_count"]),
            )
            for row in rows
        ]

    def active_customers_count(
        self,
        *,
        branch: str,
        window_start: date,
        window_end: date,
    ) -> int:
        sql = text(
            """
            SELECT COUNT(DISTINCT i.customer_id) AS active_customers
            FROM source.invoices i
            JOIN source.customers c ON c.id = i.customer_id
            WHERE i.status = 'posted'
              AND c.branch = :branch
              AND i.issued BETWEEN :window_start AND :window_end
            """
        )
        return int(
            self._session.execute(
                sql,
                {
                    "branch": branch,
                    "window_start": window_start,
                    "window_end": window_end,
                },
            ).scalar_one()
        )

    def get_customer(self, customer_id: int) -> CustomerRecord | None:
        row = (
            self._session.execute(
                text(
                    """
                    SELECT id, name, branch, tier
                    FROM source.customers
                    WHERE id = :customer_id
                    """
                ),
                {"customer_id": customer_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        return CustomerRecord(
            id=int(row["id"]),
            name=row["name"],
            branch=row["branch"],
            tier=row["tier"],
        )

    def customer_history_lines(
        self,
        *,
        branch: str,
        customer_id: int,
        start_date: date,
        end_date: date,
    ) -> list[HistoryLineRow]:
        sql = text(
            """
            SELECT i.issued,
                   i.id AS invoice_id,
                   l.service_id,
                   s.name AS service_name,
                   l.qty,
                   l.unit_rial,
                   l.discount_pct,
                   (l.qty * l.unit_rial * (100 - l.discount_pct)) / 100 AS net_amount_rial
            FROM source.invoices i
            JOIN source.lines l ON l.invoice_id = i.id
            JOIN source.services s ON s.id = l.service_id
            JOIN source.customers c ON c.id = i.customer_id
            WHERE i.customer_id = :customer_id
              AND c.branch = :branch
              AND i.status = 'posted'
              AND i.issued BETWEEN :start_date AND :end_date
            ORDER BY i.issued ASC, i.id ASC, l.service_id ASC
            """
        )
        rows = self._session.execute(
            sql,
            {
                "branch": branch,
                "customer_id": customer_id,
                "start_date": start_date,
                "end_date": end_date,
            },
        ).mappings()
        return [
            HistoryLineRow(
                issued=row["issued"],
                invoice_id=int(row["invoice_id"]),
                service_id=int(row["service_id"]),
                service_name=row["service_name"],
                qty=int(row["qty"]),
                unit_rial=int(row["unit_rial"]),
                discount_pct=int(row["discount_pct"]),
                net_amount_rial=int(row["net_amount_rial"]),
            )
            for row in rows
        ]
