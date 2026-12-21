from datetime import date

import pytest

from app.reports.calculations import (
    ZERO_BASELINE_NOTE,
    compute_monthly_change,
    month_bounds,
    parse_year_month,
    previous_month,
)


def test_positive_growth():
    result = compute_monthly_change(1_000_000, 1_250_000)
    assert result.change_rial == 250_000
    assert result.change_pct == 25.0
    assert result.change_pct_note is None


def test_negative_drop():
    result = compute_monthly_change(2_000_000, 1_500_000)
    assert result.change_rial == -500_000
    assert result.change_pct == -25.0
    assert result.change_pct_note is None


def test_zero_baseline_returns_null_pct_with_persian_explanation():
    result = compute_monthly_change(0, 5_000_000)
    assert result.change_rial == 5_000_000
    assert result.change_pct is None
    assert result.change_pct_note == ZERO_BASELINE_NOTE
    assert "صفر" in result.change_pct_note


def test_zero_baseline_when_both_months_are_zero():
    result = compute_monthly_change(0, 0)
    assert result.change_rial == 0
    assert result.change_pct is None
    assert result.change_pct_note == ZERO_BASELINE_NOTE


def test_percentage_is_rounded_to_two_decimals():
    result = compute_monthly_change(3, 4)
    assert result.change_pct == 33.33


def test_percentage_rounds_half_up():
    result = compute_monthly_change(20_000, 20_001)
    assert result.change_pct == 0.01


def test_month_bounds_and_previous_month():
    assert month_bounds("2026-02") == (date(2026, 2, 1), date(2026, 2, 28))
    assert month_bounds("2028-02") == (date(2028, 2, 1), date(2028, 2, 29))
    assert month_bounds("2026-12") == (date(2026, 12, 1), date(2026, 12, 31))
    assert previous_month("2026-01") == "2025-12"
    assert previous_month("2026-12") == "2026-11"


@pytest.mark.parametrize("value", ["2026-13", "2026-00", "2026-1", "26-12", "2026/12", "abcd-ef"])
def test_invalid_month_format_rejected(value: str):
    with pytest.raises(ValueError):
        parse_year_month(value)
