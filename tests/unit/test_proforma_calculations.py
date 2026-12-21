import pytest

from app.proformas.calculations import (
    DISCOUNT_CAPS,
    Amounts,
    DiscountCapExceededError,
    InvalidDiscountError,
    compute_amounts,
    compute_payload_hash,
    max_discount_pct,
    subscription_quantity,
    validate_discount_pct,
)

UNIT_PRICE = 3_200_000


def test_control_example_5_users_2_months_10_percent_discount():
    qty = subscription_quantity(5, 2)
    assert qty == 10
    amounts = compute_amounts(qty=qty, unit_price_rial=UNIT_PRICE, discount_pct=10)
    assert amounts == Amounts(gross_amount_rial=32_000_000, final_amount_rial=28_800_000)


def test_control_example_6_users_2_months_10_percent_discount():
    qty = subscription_quantity(6, 2)
    assert qty == 12
    amounts = compute_amounts(qty=qty, unit_price_rial=UNIT_PRICE, discount_pct=10)
    assert amounts.gross_amount_rial == 38_400_000
    assert amounts.final_amount_rial == 34_560_000


def test_zero_discount_keeps_gross_equal_to_final():
    amounts = compute_amounts(qty=3, unit_price_rial=14_000_000, discount_pct=0)
    assert amounts.gross_amount_rial == 42_000_000
    assert amounts.final_amount_rial == 42_000_000


@pytest.mark.parametrize(
    "users_count,months_count",
    [(0, 2), (5, 0), (-1, 2), (5, -2), (2.5, 2), (True, 2), (2, "3")],
)
def test_subscription_quantity_rejects_invalid_factors(users_count, months_count):
    with pytest.raises(ValueError):
        subscription_quantity(users_count, months_count)


@pytest.mark.parametrize(
    "qty,unit_price_rial,discount_pct",
    [(0, 100, 0), (-1, 100, 0), (1, 0, 0), (1, -5, 0), (1, 100, -1), (1, 100, 101)],
)
def test_compute_amounts_rejects_invalid_inputs(qty, unit_price_rial, discount_pct):
    with pytest.raises(ValueError):
        compute_amounts(
            qty=qty, unit_price_rial=unit_price_rial, discount_pct=discount_pct
        )


def test_discount_caps_match_sal02():
    assert DISCOUNT_CAPS == {"gold": 10, "standard": 5}
    assert max_discount_pct("gold") == 10
    assert max_discount_pct("standard") == 5


@pytest.mark.parametrize("tier,allowed", [("gold", 10), ("standard", 5)])
def test_validate_discount_allows_values_up_to_cap(tier, allowed):
    assert validate_discount_pct(0, tier) == 0
    assert validate_discount_pct(allowed, tier) == allowed


@pytest.mark.parametrize(
    "tier,requested,cap",
    [
        ("gold", 11, 10),
        ("gold", 25, 10),
        ("standard", 6, 5),
        ("standard", 100, 5),
    ],
)
def test_discount_exceeding_cap_returns_suggested_cap(tier, requested, cap):
    with pytest.raises(DiscountCapExceededError) as exc_info:
        validate_discount_pct(requested, tier)
    exc = exc_info.value
    assert exc.requested_discount_pct == requested
    assert exc.max_allowed_discount_pct == cap
    assert exc.suggested_discount_pct == cap
    assert exc.customer_tier == tier
    assert str(cap) in str(exc)
    assert "تخفیف" in str(exc)


@pytest.mark.parametrize(
    "bad_discount", [-1, -10, 5.5, 10.0, "10", None, True, False]
)
def test_negative_and_non_integer_discounts_rejected(bad_discount):
    with pytest.raises(InvalidDiscountError):
        validate_discount_pct(bad_discount, "gold")
    with pytest.raises(InvalidDiscountError):
        validate_discount_pct(bad_discount, "standard")


def test_unknown_tier_is_rejected():
    with pytest.raises(InvalidDiscountError):
        validate_discount_pct(0, "bronze")


def _base_payload() -> dict:
    return {
        "branch": "تهران",
        "customer": {
            "id": 1,
            "name": "آریا گستر",
            "branch": "تهران",
            "tier": "gold",
        },
        "service": {"id": 1, "name": "اشتراک مالی", "unit": "کاربر در ماه"},
        "qty": 10,
        "unit_price_rial": 3_200_000,
        "discount_pct": 10,
        "gross_amount_rial": 32_000_000,
        "final_amount_rial": 28_800_000,
    }


def test_payload_hash_is_deterministic_and_key_order_independent():
    payload = _base_payload()
    reordered = {key: payload[key] for key in reversed(list(payload))}
    digest = compute_payload_hash(payload)
    assert digest == compute_payload_hash(payload)
    assert digest == compute_payload_hash(reordered)
    assert len(digest) == 64


def _mutate_qty(payload: dict) -> None:
    payload["qty"] = payload["qty"] + 2


def _mutate_price(payload: dict) -> None:
    payload["unit_price_rial"] = payload["unit_price_rial"] + 1


def _mutate_discount(payload: dict) -> None:
    payload["discount_pct"] = payload["discount_pct"] - 1


def _mutate_service_id(payload: dict) -> None:
    payload["service"]["id"] = 2


def _mutate_service_name(payload: dict) -> None:
    payload["service"]["name"] = "اشتراک منابع انسانی"


def _mutate_service_unit(payload: dict) -> None:
    payload["service"]["unit"] = "ماه"


def _mutate_customer_tier(payload: dict) -> None:
    payload["customer"]["tier"] = "standard"


def _mutate_final_amount(payload: dict) -> None:
    payload["final_amount_rial"] = payload["final_amount_rial"] + 1


@pytest.mark.parametrize(
    "mutate",
    [
        _mutate_qty,
        _mutate_price,
        _mutate_discount,
        _mutate_service_id,
        _mutate_service_name,
        _mutate_service_unit,
        _mutate_customer_tier,
        _mutate_final_amount,
    ],
)
def test_payload_hash_changes_when_any_field_changes(mutate):
    base = _base_payload()
    changed = _base_payload()
    mutate(changed)
    assert changed != base
    assert compute_payload_hash(base) != compute_payload_hash(changed)
