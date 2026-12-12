"""Adapter interface conformance: both adapters satisfy the Protocol."""
from __future__ import annotations

import pytest

from aeigis.adapters.base import AccountDataAdapter, MarketDataAdapter
from aeigis.adapters.oanda import OandaAdapter


def test_ccxt_adapter_satisfies_market_data_protocol():
    pytest.importorskip("ccxt")
    from aeigis.adapters.ccxt import CcxtAdapter

    adapter = CcxtAdapter("fakeex", exchange=object.__new__(type("X", (), {"id": "x"})))
    assert isinstance(adapter, MarketDataAdapter)


def test_oanda_adapter_satisfies_both_protocols():
    from tests.unit.test_oanda_adapter import FakeSession

    session = FakeSession({})
    adapter = OandaAdapter("tok", "acc", session=session)  # type: ignore[arg-type]
    assert isinstance(adapter, MarketDataAdapter)
    assert isinstance(adapter, AccountDataAdapter)


def test_venue_property_exposed():
    from aeigis.contracts.enums import Venue

    from tests.unit.test_oanda_adapter import FakeSession

    oanda = OandaAdapter("tok", "acc", session=FakeSession({}))  # type: ignore[arg-type]
    assert oanda.venue is Venue.OANDA


def test_ccxt_venue_property_exposed():
    pytest.importorskip("ccxt")
    from aeigis.adapters.ccxt import CcxtAdapter
    from aeigis.contracts.enums import Venue

    ccxt_adapter = CcxtAdapter(
        "fakeex", exchange=object.__new__(type("X", (), {"id": "x"}))
    )
    assert ccxt_adapter.venue is Venue.CCXT


def test_deriv_adapter_satisfies_market_and_account_protocols():
    from aeigis.adapters.deriv import DerivAdapter
    from aeigis.contracts.enums import Venue
    from tests.unit.test_deriv_adapter import APP, TOKEN, FakeRest, FakeTransport

    adapter = DerivAdapter(
        TOKEN,
        APP,
        rest_client=FakeRest(),  # type: ignore[arg-type]
        transport=FakeTransport(),  # type: ignore[arg-type]
    )
    assert isinstance(adapter, MarketDataAdapter)
    assert isinstance(adapter, AccountDataAdapter)
    assert adapter.venue is Venue.DERIV


def test_deriv_broker_satisfies_execution_and_broker_ports():
    from aeigis.adapters.deriv import DerivBroker
    from aeigis.execution.ports import BrokerPort, ExecutionPort
    from tests.unit.test_deriv_adapter import APP, TOKEN, FakeRest, FakeTransport

    broker = DerivBroker(
        TOKEN,
        APP,
        rest_client=FakeRest(),  # type: ignore[arg-type]
        transport=FakeTransport(),  # type: ignore[arg-type]
    )
    assert isinstance(broker, ExecutionPort)
    assert isinstance(broker, BrokerPort)
