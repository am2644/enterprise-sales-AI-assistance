import re
from calendar import monthrange
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

ACTIVE_CUSTOMER_WINDOW_DAYS = 90

ZERO_BASELINE_NOTE = "فروش ماه اول صفر است؛ درصد تغییر نسبت به مبنای صفر قابل محاسبه نیست."

_MONTH_PATTERN = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


@dataclass(frozen=True)
class MonthlyChange:
    change_rial: int
    change_pct: float | None
    change_pct_note: str | None


@dataclass(frozen=True)
class ServiceSalesRow:
    service_id: int
    service_name: str
    net_sales_rial: int


def compute_monthly_change(month_1_sales_rial: int, month_2_sales_rial: int) -> MonthlyChange:
    change_rial = month_2_sales_rial - month_1_sales_rial
    if month_1_sales_rial == 0:
        return MonthlyChange(
            change_rial=change_rial,
            change_pct=None,
            change_pct_note=ZERO_BASELINE_NOTE,
        )
    pct = (Decimal(change_rial) * Decimal(100)) / Decimal(month_1_sales_rial)
    pct = pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return MonthlyChange(change_rial=change_rial, change_pct=float(pct), change_pct_note=None)


def active_customer_window(as_of_date: date) -> tuple[date, date]:
    start = as_of_date - timedelta(days=ACTIVE_CUSTOMER_WINDOW_DAYS - 1)
    return start, as_of_date


def parse_year_month(value: str) -> tuple[int, int]:
    match = _MONTH_PATTERN.fullmatch(value)
    if not match:
        raise ValueError("Month must be in YYYY-MM format")
    return int(match.group(1)), int(match.group(2))


def month_bounds(value: str) -> tuple[date, date]:
    year, month = parse_year_month(value)
    last_day = monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def previous_month(value: str) -> str:
    year, month = parse_year_month(value)
    if month == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{month - 1:02d}"


def rank_top_services(rows: Sequence[ServiceSalesRow], limit: int = 3) -> list[ServiceSalesRow]:
    ordered = sorted(rows, key=lambda row: (-row.net_sales_rial, row.service_id))
    return ordered[:limit]
