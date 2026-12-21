import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class DateRangeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date
    end_date: date

    @model_validator(mode="after")
    def validate_date_order(self) -> "DateRangeQuery":
        if self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        return self


class NetSalesQuery(DateRangeQuery):
    service_id: int | None = Field(default=None, ge=1)


class CustomerHistoryQuery(DateRangeQuery):
    pass


class AsOfQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of_date: date | None = None


class MonthlyComparisonQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month_1: str | None = None
    month_2: str | None = None

    @field_validator("month_1", "month_2")
    @classmethod
    def validate_month_format(cls, value: str | None) -> str | None:
        if value is not None and not _MONTH_PATTERN.fullmatch(value):
            raise ValueError("Month must be in YYYY-MM format")
        return value


class Period(BaseModel):
    start_date: date
    end_date: date


class PeriodMetadata(BaseModel):
    branch: str
    currency: Literal["IRR"] = "IRR"
    period: Period
    policy_refs: list[str]


class AsOfMetadata(BaseModel):
    branch: str
    currency: Literal["IRR"] = "IRR"
    as_of_date: date
    policy_refs: list[str]


class ComparisonPeriod(BaseModel):
    month_1: str
    month_2: str


class ComparisonMetadata(BaseModel):
    branch: str
    currency: Literal["IRR"] = "IRR"
    period: ComparisonPeriod
    policy_refs: list[str]


class NetSalesResponse(BaseModel):
    net_sales_rial: int
    service_id: int | None
    metadata: PeriodMetadata


class TopServiceItem(BaseModel):
    rank: int
    service_id: int
    service_name: str
    net_sales_rial: int


class TopServicesResponse(BaseModel):
    items: list[TopServiceItem]
    metadata: PeriodMetadata


class OverdueCustomerItem(BaseModel):
    customer_id: int
    customer_name: str
    overdue_rial: int
    overdue_invoice_count: int


class OverdueCustomersResponse(BaseModel):
    as_of_date: date
    customers: list[OverdueCustomerItem]
    total_overdue_rial: int
    metadata: AsOfMetadata


class ActiveCustomersResponse(BaseModel):
    active_customers: int
    window_start: date
    window_end: date
    metadata: AsOfMetadata


class MonthlyComparisonResponse(BaseModel):
    month_1: str
    month_2: str
    month_1_sales_rial: int
    month_2_sales_rial: int
    change_rial: int
    change_pct: float | None
    change_pct_note: str | None
    metadata: ComparisonMetadata


class CustomerHistoryLine(BaseModel):
    issued: date
    invoice_id: int
    service_id: int
    service_name: str
    qty: int
    unit_rial: int
    discount_pct: int
    net_amount_rial: int


class CustomerHistoryResponse(BaseModel):
    customer_id: int
    customer_name: str
    lines: list[CustomerHistoryLine]
    metadata: PeriodMetadata
