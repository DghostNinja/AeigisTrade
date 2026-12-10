"""Security tests added by the Phase 8 review.

These pin properties the review relies on: secret configuration stays out of
repr/logging views, SQL metacharacters are treated as data, and the MCP risk
path cannot change server-owned configuration.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from aeigis.adapters.oanda.adapter import OandaAdapter
from aeigis.config.settings import Settings
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle
from aeigis.data.store import MarketDataStore
from aeigis.mcp.tools import ToolPolicyError
from tests.unit.backtest_fixtures import WIN_ROWS, signal_dataset
from tests.unit.mcp_fixtures import (
    FakeAdapter,
    dataset_payload,
    make_tools,
    risk_payload,
)

UTC = timezone.utc
REPO_ROOT = Path(__file__).resolve().parents[2]


def test_env_files_are_gitignored_but_example_is_kept() -> None:
    lines = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    assert ".env" in lines
    assert ".env.*" in lines
    assert "!.env.example" in lines


def test_secret_bearing_settings_are_redacted() -> None:
    settings = Settings(
        oanda_api_token="oanda-token-secret",
        oanda_account_id="acct-123",
        ccxt_api_key="ccxt-key-secret",
        ccxt_api_secret="ccxt-secret-secret",
    )
    for view in (repr(settings), str(settings), str(settings.redacted())):
        assert "oanda-token-secret" not in view
        assert "ccxt-key-secret" not in view
        assert "ccxt-secret-secret" not in view
    # The account id is an identifier, not a secret, and is intentionally visible.
    assert settings.redacted()["oanda_api_token"] == "***"
    assert settings.redacted()["ccxt_api_key"] == "***"
    assert settings.redacted()["ccxt_api_secret"] == "***"


def test_oanda_adapter_repr_does_not_leak_token() -> None:
    adapter = OandaAdapter("oanda-token-secret", "acct-123", max_retries=0)
    assert "oanda-token-secret" not in repr(adapter)


def test_sql_metacharacters_in_symbol_are_treated_as_data(tmp_path) -> None:
    evil = "EUR/USD'; DROP TABLE candles;--"
    candle = Candle(
        symbol=evil,
        venue=Venue.OANDA,
        timeframe=Timeframe.M15,
        open_time=datetime(2026, 6, 1, 11, 45, tzinfo=UTC),
        open=Decimal("1.1000"),
        high=Decimal("1.1010"),
        low=Decimal("1.0990"),
        close=Decimal("1.1005"),
        volume=10.0,
        is_closed=True,
    )
    db = tmp_path / "injection.db"
    with MarketDataStore(str(db)) as store:
        store.upsert_candles([candle])
        store.upsert_candles([candle])
        assert store.count_candles(evil, Timeframe.M15) == 1
        read = store.get_candles(evil, Timeframe.M15)
        assert len(read) == 1
        assert read[0].symbol == evil
        # The candles table still exists and unrelated symbols remain empty.
        assert store.count_candles("EUR/USD", Timeframe.M15) == 0


def test_mcp_risk_config_is_server_owned_and_payload_cannot_change_it() -> None:
    tools = make_tools(FakeAdapter())
    server_hash = tools.risk_config.config_hash

    first = tools.risk_evaluate(risk_payload())
    second = tools.risk_evaluate(
        risk_payload(entry_price=Decimal("1.1001"), take_profit=Decimal("1.1102"))
    )

    assert first["config_hash"] == server_hash
    assert first["risk_config_hash"] == server_hash
    assert second["config_hash"] == server_hash
    assert second["risk_config_hash"] == server_hash
    assert first["authority"] == "aeigis.risk.engine"


def test_mcp_backtest_cannot_set_kill_switch() -> None:
    tools = make_tools(FakeAdapter())
    dataset = dataset_payload(signal_dataset(m5_rows=WIN_ROWS))

    with pytest.raises(ToolPolicyError):
        tools.backtest_run(
            {"dataset": dataset, "config": {"kill_switch": True}}
        )
