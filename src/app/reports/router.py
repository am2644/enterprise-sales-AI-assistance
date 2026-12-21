from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserContext
from app.core.db import get_db
from app.reports.schemas import (
    ActiveCustomersResponse,
    AsOfQuery,
    CustomerHistoryQuery,
    CustomerHistoryResponse,
    DateRangeQuery,
    MonthlyComparisonQuery,
    MonthlyComparisonResponse,
    NetSalesQuery,
    NetSalesResponse,
    OverdueCustomersResponse,
    TopServicesResponse,
)
from app.reports.service import ReportsService

router = APIRouter(prefix="/reports", tags=["reports"])


def get_reports_service(session: Annotated[Session, Depends(get_db)]) -> ReportsService:
    return ReportsService(session)


ServiceDep = Annotated[ReportsService, Depends(get_reports_service)]
CurrentUserDep = Annotated[UserContext, Depends(get_current_user)]


@router.get("/net-sales", response_model=NetSalesResponse)
def net_sales(
    query: Annotated[NetSalesQuery, Query()],
    user: CurrentUserDep,
    service: ServiceDep,
) -> NetSalesResponse:
    return service.net_sales(user, query)


@router.get("/top-services", response_model=TopServicesResponse)
def top_services(
    query: Annotated[DateRangeQuery, Query()],
    user: CurrentUserDep,
    service: ServiceDep,
) -> TopServicesResponse:
    return service.top_services(user, query)


@router.get("/overdue-customers", response_model=OverdueCustomersResponse)
def overdue_customers(
    query: Annotated[AsOfQuery, Query()],
    user: CurrentUserDep,
    service: ServiceDep,
) -> OverdueCustomersResponse:
    return service.overdue_customers(user, query)


@router.get("/active-customers", response_model=ActiveCustomersResponse)
def active_customers(
    query: Annotated[AsOfQuery, Query()],
    user: CurrentUserDep,
    service: ServiceDep,
) -> ActiveCustomersResponse:
    return service.active_customers(user, query)


@router.get("/monthly-comparison", response_model=MonthlyComparisonResponse)
def monthly_comparison(
    query: Annotated[MonthlyComparisonQuery, Query()],
    user: CurrentUserDep,
    service: ServiceDep,
) -> MonthlyComparisonResponse:
    return service.monthly_comparison(user, query)


@router.get("/customer-history/{customer_id}", response_model=CustomerHistoryResponse)
def customer_history(
    customer_id: int,
    query: Annotated[CustomerHistoryQuery, Query()],
    user: CurrentUserDep,
    service: ServiceDep,
) -> CustomerHistoryResponse:
    return service.customer_history(user, customer_id, query)
