"""金额解析与比较：方案造价、窗口余额与台账发生金额统一按两位小数处理。"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def parse_amount(value: Any) -> Decimal | None:
    """把登记值解析成两位小数金额；无法解析或非有限数时返回 None。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    return amount.quantize(CENT)


def to_number(amount: Decimal) -> float:
    """存储层仍用 JSON 数字落库，比较逻辑一律走 parse_amount。"""
    return float(amount.quantize(CENT))
