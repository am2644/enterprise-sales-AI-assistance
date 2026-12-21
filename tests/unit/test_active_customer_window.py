from datetime import date, timedelta

from app.reports.calculations import active_customer_window


def test_base_date_window_is_the_exact_90_day_window():
    start, end = active_customer_window(date(2026, 12, 31))
    assert start == date(2026, 10, 3)
    assert end == date(2026, 12, 31)
    assert (end - start).days == 89
    assert (end - start).days + 1 == 90


def test_window_boundaries_are_inclusive():
    start, end = active_customer_window(date(2026, 12, 31))
    # 2026-10-03 is inside the window; 2026-10-02 (one day earlier) is outside.
    assert start <= date(2026, 10, 3) <= end
    assert date(2026, 10, 2) < start
    assert start == end - timedelta(days=89)


def test_window_for_other_as_of_date():
    start, end = active_customer_window(date(2026, 11, 30))
    assert start == date(2026, 9, 2)
    assert end == date(2026, 11, 30)
    assert (end - start).days + 1 == 90


def test_window_spanning_leap_day():
    start, end = active_customer_window(date(2028, 3, 1))
    assert start == date(2027, 12, 3)
    assert end == date(2028, 3, 1)
    assert (end - start).days + 1 == 90
