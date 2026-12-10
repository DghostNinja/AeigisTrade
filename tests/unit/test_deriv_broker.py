"""Offline Deriv execution adapter tests (no network, no real orders)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from aeigis.adapters.deriv import DerivApiError, DerivBroker
from aeigis.adapters.errors import AdapterAuthError
from aeigis.contracts.enums import OrderType, Side, Venue
from aeigis.contracts.timestamps import now_utc
from aeigis.execution import (
    BrokerError,
    ExecutionService,
    OrderIntent,
    OrderRequest,
    OrderState,
    OrderStore,
    UnknownOrderError,
)
from tests.unit.test_deriv_adapter import (
    APP,
    DEMO_ACCOUNT,
    REAL_ACCOUNT,
    TOKEN,
    FakeRest,
    FakeTransport,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def make_broker(
    routes=None,
    *,
    accounts=None,
    demo: bool = True,
    allow_live: bool = False,
):
    rest = FakeRest(accounts)
    transport = FakeTransport(routes)
    broker = DerivBroker(
        TOKEN,
        APP,
        demo=demo,
        allow_live=allow_live,
        rest_client=rest,
        transport=transport,
        max_retries=0,
    )
    return broker, rest, transport


def _request(client_order_id: str = "aeigis-drill-1", symbol: str = "BTC/USD") -> OrderRequest:
    return OrderRequest(
        client_order_id=client_order_id,
        proposal_id="drill-proposal",
        symbol=symbol,
        venue=Venue.DERIV,
        side=Side.LONG,
        order_type=OrderType.MARKET,
        volume=Decimal("1"),
        submitted_at=NOW,
    )


def _proposal():
    return {
        "proposal": {
            "id": "proposal-id-1",
            "ask_price": 1.0,
            "spot": 47374.03,
            "date_start": 1796940000,
        }
    }


def _buy():
    return {
        "buy": {
            "contract_id": 12345,
            "buy_price": 1.0,
            "purchase_time": 1796940000,
            "transaction_id": 555,
        }
    }


class TestSubmit:
    def test_submit_builds_multiplier_proposal_then_buys(self):
        broker, _, transport = make_broker(
            {("proposal", True): _proposal(), ("buy", True): _buy()}
        )
        snapshot = broker.submit(_request())
        assert snapshot.state is OrderState.SUBMITTED
        assert snapshot.broker_order_id == "12345"
        assert snapshot.filled_volume == Decimal("1")
        assert snapshot.remaining_volume == Decimal("0")

        proposal_call = transport.calls[0]
        assert proposal_call["authenticated"] is True
        assert proposal_call["account_id"] == "DOT95426229"
        assert proposal_call["payload"] == {
            "proposal": 1,
            "amount": 1.0,
            "basis": "stake",
            "contract_type": "MULTUP",
            "currency": "USD",
            "underlying_symbol": "cryBTCUSD",
            "multiplier": 100,
        }
        buy_call = transport.calls[1]
        assert buy_call["payload"]["buy"] == "proposal-id-1"
        assert buy_call["payload"]["price"] == 1.0
        assert buy_call["payload"]["passthrough"] == {
            "client_order_id": "aeigis-drill-1"
        }
        fills = broker.fills("aeigis-drill-1")
        assert len(fills) == 1
        assert fills[0].price == Decimal("1.0")
        assert fills[0].volume == Decimal("1")

    def test_short_crypto_maps_to_multdown(self):
        broker, _, transport = make_broker(
            {("proposal", True): _proposal(), ("buy", True): _buy()}
        )
        request = _request().model_copy(update={"side": Side.SHORT})
        broker.submit(request)
        assert transport.calls[0]["payload"]["contract_type"] == "MULTDOWN"

    def test_forex_long_maps_to_call_with_duration(self):
        broker, _, transport = make_broker(
            {("proposal", True): _proposal(), ("buy", True): _buy()}
        )
        broker.submit(_request(symbol="EUR/USD"))
        payload = transport.calls[0]["payload"]
        assert payload["contract_type"] == "CALL"
        assert payload["duration"] == 15
        assert payload["duration_unit"] == "m"
        assert payload["underlying_symbol"] == "frxEURUSD"
        assert "multiplier" not in payload

    def test_double_submit_is_idempotent(self):
        broker, _, transport = make_broker(
            {("proposal", True): _proposal(), ("buy", True): _buy()}
        )
        first = broker.submit(_request())
        second = broker.submit(_request())
        assert first == second
        assert [c["key"] for c in transport.calls] == ["proposal", "buy"]


class TestStatusAndCancel:
    def test_open_contract_status_is_submitted(self):
        broker, _, transport = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("proposal_open_contract", True): {
                    "proposal_open_contract": {
                        "contract_id": 12345,
                        "status": "open",
                        "is_sold": 0,
                        "is_expired": 0,
                        "current_spot_time": 1796940060,
                    }
                },
            }
        )
        broker.submit(_request())
        status = broker.status("aeigis-drill-1")
        assert status.state is OrderState.SUBMITTED
        assert status.raw_status == "open"

    def test_won_contract_status_is_terminal_filled(self):
        broker, _, _ = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("proposal_open_contract", True): {
                    "proposal_open_contract": {
                        "contract_id": 12345,
                        "status": "won",
                        "is_sold": 0,
                        "is_expired": 1,
                        "sell_time": 1796940300,
                    }
                },
            }
        )
        broker.submit(_request())
        status = broker.status("aeigis-drill-1")
        assert status.state is OrderState.FILLED

    def test_cancel_prefers_native_cancel(self):
        broker, _, transport = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("cancel", True): {
                    "cancel": {"contract_id": 12345, "sold_for": 1.0}
                },
            }
        )
        broker.submit(_request())
        canceled = broker.cancel("aeigis-drill-1", occurred_at=NOW)
        assert canceled.state is OrderState.CANCELED
        assert transport.calls[-1]["payload"] == {"cancel": 12345}

    def test_cancel_falls_back_to_sell_when_not_cancellable(self):
        broker, _, transport = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("cancel", True): DerivApiError(
                    "Deriv error ContractBuyValidationError: not cancellable",
                    code="ContractBuyValidationError",
                ),
                ("sell", True): {
                    "sell": {"contract_id": 12345, "sold_for": 0.9}
                },
            }
        )
        broker.submit(_request())
        canceled = broker.cancel("aeigis-drill-1", occurred_at=NOW)
        assert canceled.state is OrderState.CANCELED
        assert transport.calls[-1]["payload"] == {"sell": 12345, "price": 0}

    def test_cancel_is_idempotent_after_terminal_state(self):
        broker, _, transport = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("cancel", True): {
                    "cancel": {"contract_id": 12345, "sold_for": 1.0}
                },
            }
        )
        broker.submit(_request())
        broker.cancel("aeigis-drill-1", occurred_at=NOW)
        calls = len(transport.calls)
        again = broker.cancel("aeigis-drill-1", occurred_at=NOW)
        assert again.state is OrderState.CANCELED
        assert len(transport.calls) == calls

    def test_unknown_order_raises(self):
        broker, _, _ = make_broker({})
        with pytest.raises(UnknownOrderError):
            broker.status("missing")
        with pytest.raises(UnknownOrderError):
            broker.cancel("missing", occurred_at=NOW)
        with pytest.raises(UnknownOrderError):
            broker.fills("missing")


class TestSafety:
    def test_demo_mode_with_only_real_accounts_refuses(self):
        broker, _, _ = make_broker({}, accounts=[REAL_ACCOUNT], demo=True)
        with pytest.raises(AdapterAuthError):
            broker.submit(_request())

    def test_non_demo_requires_explicit_allow_live(self):
        broker, _, _ = make_broker({}, accounts=[REAL_ACCOUNT], demo=False)
        with pytest.raises(BrokerError, match="non-demo"):
            broker.submit(_request())
        assert broker._contracts == {}

    def test_repr_does_not_leak_token(self):
        broker, _, _ = make_broker({})
        assert TOKEN not in repr(broker)
        assert TOKEN not in repr(broker._rest)


class TestSnapshot:
    def test_snapshot_maps_portfolio_contracts(self):
        portfolio = {
            "portfolio": {
                "contracts": [
                    {
                        "contract_id": 999,
                        "contract_type": "MULTUP",
                        "underlying_symbol": "cryBTCUSD",
                        "buy_price": 1.0,
                        "purchase_time": 1796940000,
                    }
                ]
            }
        }
        broker, _, _ = make_broker({("portfolio", True): portfolio})
        snapshot = broker.snapshot()
        assert snapshot.source == "deriv-demo"
        assert len(snapshot.positions) == 1
        assert snapshot.positions[0].symbol == "BTC/USD"
        assert snapshot.positions[0].side is Side.LONG
        assert len(snapshot.open_orders) == 1
        assert snapshot.open_orders[0].client_order_id == "deriv-999"


class TestExecutionServiceIntegration:
    def test_submit_cancel_and_reconcile_through_execution_service(self):
        broker, _, _ = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("cancel", True): DerivApiError(
                    "not cancellable", code="ContractBuyValidationError"
                ),
                ("sell", True): {"sell": {"contract_id": 12345, "sold_for": 1.0}},
                ("portfolio", True): {"portfolio": {"contracts": []}},
            }
        )
        store = OrderStore(":memory:")
        service = ExecutionService(store, broker)
        intent = OrderIntent(
            proposal_id="drill-intent",
            symbol="BTC/USD",
            venue=Venue.DERIV,
            side=Side.LONG,
            volume=Decimal("1"),
            reference_price=Decimal("47374.03"),
        )
        record = service.submit(intent, occurred_at=NOW)
        assert record.state is OrderState.SUBMITTED
        assert record.filled_volume == Decimal("1")

        canceled = service.cancel(record.client_order_id, occurred_at=NOW)
        assert canceled.state is OrderState.CANCELED
        assert service.reconcile(occurred_at=NOW).reconciled is True


class TestUnsupportedSemantics:
    def test_price_sl_tp_is_refused_not_silently_dropped(self):
        broker, _, transport = make_broker(
            {("proposal", True): _proposal(), ("buy", True): _buy()}
        )
        request = _request().model_copy(
            update={
                "stop_loss": Decimal("40000"),
                "take_profit": Decimal("50000"),
            }
        )
        with pytest.raises(BrokerError, match="SL/TP"):
            broker.submit(request)
        assert transport.calls == []


class TestStatusMappingAndFailures:
    def test_sold_contract_status_is_canceled(self):
        broker, _, _ = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("proposal_open_contract", True): {
                    "proposal_open_contract": {
                        "contract_id": 12345,
                        "status": "sold",
                        "is_sold": 1,
                        "sell_time": 1796940300,
                    }
                },
            }
        )
        broker.submit(_request())
        assert broker.status("aeigis-drill-1").state is OrderState.CANCELED

    def test_both_cancel_and_sell_failing_raises_broker_error(self):
        broker, _, _ = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("cancel", True): DerivApiError("no", code="ContractBuyValidationError"),
                ("sell", True): DerivApiError("no", code="ContractBuyValidationError"),
            }
        )
        broker.submit(_request())
        with pytest.raises(BrokerError, match="neither cancel nor sell"):
            broker.cancel("aeigis-drill-1", occurred_at=NOW)

    def test_submit_network_error_maps_to_broker_network_error(self):
        from aeigis.adapters.errors import DataUnavailableError
        from aeigis.execution import BrokerNetworkError

        broker, _, _ = make_broker(
            {("proposal", True): DataUnavailableError("down")}
        )
        with pytest.raises(BrokerNetworkError):
            broker.submit(_request())

    def test_proposal_venue_error_maps_to_broker_error(self):
        from aeigis.adapters.errors import VenueRequestError

        broker, _, _ = make_broker(
            {("proposal", True): VenueRequestError("bad", status_code=400)}
        )
        with pytest.raises(BrokerError, match="proposal"):
            broker.submit(_request())

    def test_snapshot_includes_known_local_open_record(self):
        broker, _, _ = make_broker(
            {
                ("proposal", True): _proposal(),
                ("buy", True): _buy(),
                ("portfolio", True): {"portfolio": {"contracts": []}},
            }
        )
        broker.submit(_request())
        snapshot = broker.snapshot()
        assert len(snapshot.open_orders) == 1
        assert snapshot.open_orders[0].broker_order_id == "12345"
