import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

DISCOUNT_CAPS: dict[str, int] = {"gold": 10, "standard": 5}
SUBSCRIPTION_UNIT = "کاربر در ماه"
POLICY_REFS = ["OPS-01", "OPS-02", "SAL-02"]


class InvalidDiscountError(ValueError):
    pass


class DiscountCapExceededError(ValueError):
    def __init__(
        self,
        *,
        requested_discount_pct: int,
        max_allowed_discount_pct: int,
        customer_tier: str,
    ) -> None:
        tier_label = "طلایی (gold)" if customer_tier == "gold" else "عادی (standard)"
        message = (
            f"درخواست تخفیف {requested_discount_pct}٪ از سقف مجاز تخفیف برای مشتری "
            f"{tier_label} ({max_allowed_discount_pct}٪) بیشتر است. حداکثر تخفیف مجاز "
            f"{max_allowed_discount_pct}٪ است؛ لطفاً تخفیف را به "
            f"{max_allowed_discount_pct}٪ تغییر دهید."
        )
        super().__init__(message)
        self.message = message
        self.requested_discount_pct = requested_discount_pct
        self.max_allowed_discount_pct = max_allowed_discount_pct
        self.suggested_discount_pct = max_allowed_discount_pct
        self.customer_tier = customer_tier


def max_discount_pct(customer_tier: str) -> int:
    if customer_tier not in DISCOUNT_CAPS:
        raise InvalidDiscountError(f"Unsupported customer tier: {customer_tier}")
    return DISCOUNT_CAPS[customer_tier]


def validate_discount_pct(discount_pct: int, customer_tier: str) -> int:
    if isinstance(discount_pct, bool) or not isinstance(discount_pct, int):
        raise InvalidDiscountError("discount_pct must be an integer")
    if discount_pct < 0:
        raise InvalidDiscountError("discount_pct must be a non-negative integer")
    cap = max_discount_pct(customer_tier)
    if discount_pct > cap:
        raise DiscountCapExceededError(
            requested_discount_pct=discount_pct,
            max_allowed_discount_pct=cap,
            customer_tier=customer_tier,
        )
    return discount_pct


@dataclass(frozen=True)
class Amounts:
    gross_amount_rial: int
    final_amount_rial: int


def compute_amounts(*, qty: int, unit_price_rial: int, discount_pct: int) -> Amounts:
    for name, value in (("qty", qty), ("unit_price_rial", unit_price_rial)):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} must be a positive integer")
    if isinstance(discount_pct, bool) or not isinstance(discount_pct, int):
        raise InvalidDiscountError("discount_pct must be an integer")
    if not 0 <= discount_pct <= 100:
        raise InvalidDiscountError("discount_pct must be between 0 and 100")
    gross = qty * unit_price_rial
    final = (gross * (100 - discount_pct)) // 100
    return Amounts(gross_amount_rial=gross, final_amount_rial=final)


def is_subscription_unit(unit: str) -> bool:
    return unit == SUBSCRIPTION_UNIT


def subscription_quantity(users_count: int, months_count: int) -> int:
    for name, value in (("users_count", users_count), ("months_count", months_count)):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} must be a positive integer")
    return users_count * months_count


def compute_payload_hash(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
