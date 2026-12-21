from app.reports.calculations import ServiceSalesRow, rank_top_services


def _row(service_id: int, net: int) -> ServiceSalesRow:
    return ServiceSalesRow(
        service_id=service_id, service_name=f"service-{service_id}", net_sales_rial=net
    )


def test_orders_by_net_sales_descending():
    rows = [_row(2, 200_000), _row(1, 300_000), _row(3, 100_000)]
    ranked = rank_top_services(rows)
    assert [row.service_id for row in ranked] == [1, 2, 3]


def test_tie_breaker_prefers_smaller_service_id():
    rows = [_row(7, 500_000), _row(2, 500_000), _row(5, 500_000), _row(1, 500_000)]
    ranked = rank_top_services(rows, limit=3)
    assert [row.service_id for row in ranked] == [1, 2, 5]


def test_tie_order_is_independent_of_input_order():
    rows = [_row(3, 100_000), _row(1, 100_000), _row(2, 100_000)]
    assert [row.service_id for row in rank_top_services(rows)] == [1, 2, 3]
    assert [row.service_id for row in rank_top_services(list(reversed(rows)))] == [1, 2, 3]


def test_returns_at_most_three_rows():
    rows = [_row(index, index * 100_000) for index in range(1, 6)]
    ranked = rank_top_services(rows, limit=3)
    assert len(ranked) == 3
    assert [row.service_id for row in ranked] == [5, 4, 3]


def test_handles_fewer_than_three_rows_and_empty_input():
    assert [row.service_id for row in rank_top_services([_row(4, 100)])] == [4]
    assert rank_top_services([]) == []
