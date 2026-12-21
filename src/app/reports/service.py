from datetime import date

from sqlalchemy.orm import Session

from app.auth.schemas import UserContext
from app.core.config import get_settings
from app.core.exceptions import ForbiddenError, NotFoundError
from app.reports import calculations
from app.reports.repository import ReportsRepository
from app.reports.schemas import (
    ActiveCustomersResponse,
    AsOfMetadata,
    AsOfQuery,
    ComparisonMetadata,
    ComparisonPeriod,
    CustomerHistoryLine,
    CustomerHistoryQuery,
    CustomerHistoryResponse,
    DateRangeQuery,
    MonthlyComparisonQuery,
    MonthlyComparisonResponse,
    NetSalesQuery,
    NetSalesResponse,
    OverdueCustomerItem,
    OverdueCustomersResponse,
    Period,
    PeriodMetadata,
    TopServiceItem,
    TopServicesResponse,
)

TOP_SERVICES_LIMIT = 3


class ReportsService:
    def __init__(self, session: Session) -> None:
        self._repo = ReportsRepository(session)
        self._settings = get_settings()

    @property
    def base_date(self) -> date:
        return self._settings.base_date

    def net_sales(self, user: UserContext, query: NetSalesQuery) -> NetSalesResponse:
        if query.service_id is not None and not self._repo.is_service_present(query.service_id):
            raise NotFoundError(f"Service {query.service_id} not found")
        amount = self._repo.net_sales_rial(
            branch=user.branch,
            start_date=query.start_date,
            end_date=query.end_date,
            service_id=query.service_id,
        )
        return NetSalesResponse(
            net_sales_rial=amount,
            service_id=query.service_id,
            metadata=PeriodMetadata(
                branch=user.branch,
                period=Period(start_date=query.start_date, end_date=query.end_date),
                policy_refs=["FIN-01"],
            ),
        )

    def top_services(self, user: UserContext, query: DateRangeQuery) -> TopServicesResponse:
        rows = self._repo.top_services(
            branch=user.branch,
            start_date=query.start_date,
            end_date=query.end_date,
            limit=TOP_SERVICES_LIMIT,
        )
        ranked = calculations.rank_top_services(rows, limit=TOP_SERVICES_LIMIT)
        items = [
            TopServiceItem(
                rank=index,
                service_id=row.service_id,
                service_name=row.service_name,
                net_sales_rial=row.net_sales_rial,
            )
            for index, row in enumerate(ranked, start=1)
        ]
        return TopServicesResponse(
            items=items,
            metadata=PeriodMetadata(
                branch=user.branch,
                period=Period(start_date=query.start_date, end_date=query.end_date),
                policy_refs=["FIN-01"],
            ),
        )

    def overdue_customers(
        self, user: UserContext, query: AsOfQuery
    ) -> OverdueCustomersResponse:
        as_of_date = query.as_of_date or self.base_date
        rows = self._repo.overdue_customers(branch=user.branch, as_of_date=as_of_date)
        customers = [
            OverdueCustomerItem(
                customer_id=row.customer_id,
                customer_name=row.customer_name,
                overdue_rial=row.overdue_rial,
                overdue_invoice_count=row.overdue_invoice_count,
            )
            for row in rows
        ]
        return OverdueCustomersResponse(
            as_of_date=as_of_date,
            customers=customers,
            total_overdue_rial=sum(customer.overdue_rial for customer in customers),
            metadata=AsOfMetadata(
                branch=user.branch,
                as_of_date=as_of_date,
                policy_refs=["FIN-02"],
            ),
        )

    def active_customers(
        self, user: UserContext, query: AsOfQuery
    ) -> ActiveCustomersResponse:
        as_of_date = query.as_of_date or self.base_date
        window_start, window_end = calculations.active_customer_window(as_of_date)
        count = self._repo.active_customers_count(
            branch=user.branch,
            window_start=window_start,
            window_end=window_end,
        )
        return ActiveCustomersResponse(
            active_customers=count,
            window_start=window_start,
            window_end=window_end,
            metadata=AsOfMetadata(
                branch=user.branch,
                as_of_date=as_of_date,
                policy_refs=["CRM-01"],
            ),
        )

    def monthly_comparison(
        self, user: UserContext, query: MonthlyComparisonQuery
    ) -> MonthlyComparisonResponse:
        month_2 = query.month_2 or self.base_date.strftime("%Y-%m")
        month_1 = query.month_1 or calculations.previous_month(month_2)
        start_1, end_1 = calculations.month_bounds(month_1)
        start_2, end_2 = calculations.month_bounds(month_2)
        sales_1 = self._repo.net_sales_rial(
            branch=user.branch, start_date=start_1, end_date=end_1
        )
        sales_2 = self._repo.net_sales_rial(
            branch=user.branch, start_date=start_2, end_date=end_2
        )
        change = calculations.compute_monthly_change(sales_1, sales_2)
        return MonthlyComparisonResponse(
            month_1=month_1,
            month_2=month_2,
            month_1_sales_rial=sales_1,
            month_2_sales_rial=sales_2,
            change_rial=change.change_rial,
            change_pct=change.change_pct,
            change_pct_note=change.change_pct_note,
            metadata=ComparisonMetadata(
                branch=user.branch,
                period=ComparisonPeriod(month_1=month_1, month_2=month_2),
                policy_refs=["FIN-01"],
            ),
        )

    def customer_history(
        self,
        user: UserContext,
        customer_id: int,
        query: CustomerHistoryQuery,
    ) -> CustomerHistoryResponse:
        customer = self._repo.get_customer(customer_id)
        if customer is None:
            raise NotFoundError(f"Customer {customer_id} not found")
        if customer.branch != user.branch:
            raise ForbiddenError("Access denied: customer belongs to another branch")
        rows = self._repo.customer_history_lines(
            branch=user.branch,
            customer_id=customer_id,
            start_date=query.start_date,
            end_date=query.end_date,
        )
        lines = [
            CustomerHistoryLine(
                issued=row.issued,
                invoice_id=row.invoice_id,
                service_id=row.service_id,
                service_name=row.service_name,
                qty=row.qty,
                unit_rial=row.unit_rial,
                discount_pct=row.discount_pct,
                net_amount_rial=row.net_amount_rial,
            )
            for row in rows
        ]
        return CustomerHistoryResponse(
            customer_id=customer.id,
            customer_name=customer.name,
            lines=lines,
            metadata=PeriodMetadata(
                branch=user.branch,
                period=Period(start_date=query.start_date, end_date=query.end_date),
                policy_refs=["FIN-01"],
            ),
        )
