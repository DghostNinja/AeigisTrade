from __future__ import annotations

from decimal import Decimal

from aeigis.contracts.enums import Side
from aeigis.risk import evaluate
from tests.unit.risk_fixtures import check, make_request, make_spec


def test_approved_sizing_from_contract_spec() -> None:
    decision = evaluate(make_request())
    assert decision.approved
    assert decision.outcome.value == "APPROVED"
    assert decision.final_volume == Decimal("0.3")
    assert decision.raw_volume == Decimal("0.3")
    assert decision.monetary_risk == Decimal("150")
    assert decision.risk_pct_of_equity == Decimal("1.5")
    assert decision.gross_rr == Decimal("2")
    assert decision.effective_rr == Decimal("2")
    assert decision.costs.total_cost == Decimal("0")
    assert decision.exposure.proposed == Decimal("33000")
    assert decision.failed_checks == ()


def test_short_sizing_uses_same_contract_math() -> None:
    decision = evaluate(
        make_request(
            side=Side.SHORT,
            entry_price=Decimal("1.1000"),
            stop_loss=Decimal("1.1050"),
            take_profit=Decimal("1.0900"),
        )
    )
    assert decision.approved
    assert decision.final_volume == Decimal("0.3")
    assert decision.monetary_risk == Decimal("150")
    assert check(decision, "stop_loss_side").passed
    assert check(decision, "take_profit_side").passed


def test_volume_rounds_down_to_step_never_exceeding_risk() -> None:
    decision = evaluate(
        make_request(
            stop_loss=Decimal("1.0958"),
            take_profit=Decimal("1.1084"),
        )
    )
    assert decision.approved
    assert Decimal("0.35") < decision.raw_volume < Decimal("0.36")
    assert decision.final_volume == Decimal("0.35")
    assert decision.final_volume % Decimal("0.01") == 0
    assert decision.monetary_risk == Decimal("147.0")
    assert decision.monetary_risk <= Decimal("150")
    assert check(decision, "volume_step").passed


def test_volume_below_minimum_is_rejected() -> None:
    decision = evaluate(make_request(equity=Decimal("100"), balance=Decimal("100")))
    assert not decision.approved
    assert decision.final_volume is None
    assert not check(decision, "volume_min").passed
    assert "volume_min" in {item.check_id for item in decision.failed_checks}


def test_volume_above_maximum_is_capped_within_risk() -> None:
    decision = evaluate(
        make_request(
            equity=Decimal("100000"),
            balance=Decimal("100000"),
            peak_equity=Decimal("100000"),
            stop_loss=Decimal("1.0990"),
            take_profit=Decimal("1.1020"),
            spec=make_spec(max_volume=Decimal("1")),
        )
    )
    assert decision.approved
    assert decision.final_volume == Decimal("1")
    assert decision.monetary_risk == Decimal("100")
    assert decision.monetary_risk <= Decimal("500")
    assert check(decision, "volume_max").passed


def test_maximum_is_floored_to_volume_step() -> None:
    decision = evaluate(
        make_request(
            equity=Decimal("100000"),
            balance=Decimal("100000"),
            peak_equity=Decimal("100000"),
            stop_loss=Decimal("1.0990"),
            take_profit=Decimal("1.1020"),
            spec=make_spec(max_volume=Decimal("1.005")),
        )
    )
    assert decision.final_volume == Decimal("1.00")
    assert decision.final_volume <= Decimal("1.005")


def test_missing_step_quantizes_down_without_exceeding_risk() -> None:
    decision = evaluate(
        make_request(
            stop_loss=Decimal("1.0958"),
            take_profit=Decimal("1.1084"),
            spec=make_spec(volume_step=None, min_volume=None),
        )
    )
    assert decision.approved
    assert decision.final_volume == Decimal("0.35714285")
    assert decision.monetary_risk <= Decimal("150")


def test_costs_widen_effective_risk_reduce_reward_and_rr() -> None:
    decision = evaluate(
        make_request(
            spread=Decimal("0.0002"),
            slippage_per_side=Decimal("0.0001"),
            commission_per_lot=Decimal("5"),
        )
    )
    assert not decision.approved
    assert not check(decision, "risk_reward").passed
    assert decision.gross_rr == Decimal("2")
    assert decision.effective_rr < decision.gross_rr
    assert decision.effective_risk_price == Decimal("0.0054")
    assert decision.effective_reward_price == Decimal("0.0096")
    assert decision.costs.spread_cost == Decimal("5.4")
    assert decision.costs.slippage_cost == Decimal("5.4")
    assert decision.costs.commission_cost == Decimal("2.7")
    assert decision.costs.total_cost == Decimal("13.5")
    assert decision.monetary_risk == Decimal("148.5")
    assert decision.monetary_risk <= Decimal("150")
