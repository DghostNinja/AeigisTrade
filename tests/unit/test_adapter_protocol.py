"""Adapter interface conformance: both adapters satisfy the Protocol."""
from __future__ import annotations

from aeigis.adapters.base import AccountDataAdapter, MarketDataAdapter
from aeigis.adapters.ccxt import CcxtAdapter
from aeigis.adapters.oanda import OandaAdapter


def test_ccxt_adapter_satisfies_market_data_protocol():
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
    ccxt_adapter = CcxtAdapter("fakeex", exchange=object.__new__(type("X", (), {"id": "x"})))
    assert oanda.venue is Venue.OANDA
    assert ccxt_adapter.venue is Venue.CCXT
