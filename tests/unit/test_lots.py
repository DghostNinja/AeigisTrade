"""Lot sizing must never round up into an oversized trade.

Aeigis sizes in its own volume units, which are not broker lots, so the last mile
to a real account is computed here and pinned by tests. The dangerous case is the
broker minimum lot: if 0.01 lots already risks more than the budget, the answer is
"do not take it", never a rounded-up size.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from aeigis.lots import lots_for_risk


def test_standard_fx_lot_is_risk_divided_by_stop_value() -> None:
    # GBP/USD, 20 pip stop: one lot risks 200 USD, so 7.50 USD buys 0.03 lots.
    result = lots_for_risk("GBP/USD", Decimal("1.30000"), Decimal("1.29800"),
                           Decimal("500"), Decimal("1.5"))
    assert result["risk_usd"] == Decimal("7.500")
    assert result["risk_per_lot_usd"] == Decimal("200.00")
    assert result["lots"] == Decimal("0.03")
    assert result["executable"] is True
    assert result["lots"] <= result["raw_lots"]


def test_gold_min_lot_can_exceed_the_budget() -> None:
    # XAU/USD, 24.00 stop, 100 oz per lot: 0.01 lots risks 24 USD > 7.50 budget.
    result = lots_for_risk("XAU/USD", Decimal("3714.00"), Decimal("3690.00"),
                           Decimal("500"), Decimal("1.5"))
    assert result["executable"] is False
    assert result["lots"] < Decimal("0.01")
    assert result["min_lot_risk_usd"] == Decimal("24.00")


def test_lots_round_down_never_up() -> None:
    result = lots_for_risk("GBP/USD", Decimal("1.30000"), Decimal("1.29700"),
                           Decimal("1000"), Decimal("1.0"))
    assert result["raw_lots"] == Decimal("0.03333333333333333333333333333")
    assert result["lots"] == Decimal("0.03")
    assert result["lots"] < result["raw_lots"]


def test_zero_distance_stop_is_rejected() -> None:
    with pytest.raises(ValueError):
        lots_for_risk("GBP/USD", Decimal("1.3"), Decimal("1.3"), Decimal("500"), Decimal("1"))


def test_deriv_code_is_accepted() -> None:
    by_code = lots_for_risk("frxGBPUSD", Decimal("1.30000"), Decimal("1.29800"),
                            Decimal("500"), Decimal("1.5"))
    by_name = lots_for_risk("GBP/USD", Decimal("1.30000"), Decimal("1.29800"),
                            Decimal("500"), Decimal("1.5"))
    assert by_code["lots"] == by_name["lots"]
