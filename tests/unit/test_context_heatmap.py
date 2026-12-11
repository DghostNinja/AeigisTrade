"""CoinGecko parsing and breadth math."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

import pytest

from aeigis.context.heatmap import (
    HeatmapFetchError,
    build_heatmap,
    compute_breadth,
    parse_markets,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "context"
UTC = timezone.utc
CAPTURED = datetime(2026, 12, 11, 22, 0, tzinfo=UTC)


def _payload():
    return json.loads(
        (FIXTURES / "coingecko_markets.json").read_text(encoding="utf-8")
    )


def test_parse_markets_keeps_rank_order_and_top_n() -> None:
    coins = parse_markets(_payload(), top_n=25)
    assert len(coins) == 25
    assert coins[0].symbol == "BTC"
    assert coins[0].market_cap_rank == 1
    assert [coin.market_cap_rank for coin in coins] == list(range(1, 26))


def test_parse_markets_skips_unusable_rows() -> None:
    payload = _payload()[:2] + [
        {"id": "", "symbol": "bad", "name": "Bad"},
        {"id": "dup", "symbol": "dup", "name": "Dup", "market_cap_rank": 1},
        {"id": "dup", "symbol": "dup", "name": "Dup two", "market_cap_rank": 2},
        "not a row",
    ]
    coins = parse_markets(payload)
    assert len(coins) == 3
    assert sum(1 for coin in coins if coin.coin_id == "dup") == 1


def test_non_list_payload_is_rejected() -> None:
    with pytest.raises(HeatmapFetchError):
        parse_markets({"id": "bitcoin"})


def test_breadth_math_matches_raw_fixture() -> None:
    coins = parse_markets(_payload(), top_n=25)
    changes = [
        coin.change_24h for coin in coins if coin.change_24h is not None
    ]
    caps = [coin.market_cap for coin in coins if coin.market_cap is not None]
    expected_up = sum(1 for change in changes if change > 0) / len(coins) * 100.0
    expected_median = float(median(changes))
    expected_cap = float(sum(caps))

    percent_up, median_change, total_cap, read, up_count, down_count = (
        compute_breadth(coins)
    )
    assert percent_up == pytest.approx(expected_up)
    assert median_change == pytest.approx(expected_median)
    assert total_cap == pytest.approx(expected_cap)
    assert up_count + down_count <= len(coins)
    assert "24 hours" in read


def test_breadth_read_uses_risk_off_when_breadth_is_weak() -> None:
    coins = parse_markets(_payload(), top_n=25)
    percent_up, _, _, read, _, _ = compute_breadth(coins)
    assert percent_up is not None and percent_up <= 35
    assert read.startswith("Risk-off")


def test_breadth_read_uses_risk_on_when_breadth_is_strong() -> None:
    coins = parse_markets(_payload(), top_n=25)
    created = [
        type(coin)(
            coin_id=coin.coin_id,
            symbol=coin.symbol,
            name=coin.name,
            market_cap_rank=coin.market_cap_rank,
            current_price=coin.current_price,
            market_cap=coin.market_cap,
            change_24h=1.5,
        )
        for coin in coins
    ]
    _, _, _, read, up_count, _ = compute_breadth(created)
    assert up_count == len(created)
    assert read.startswith("Risk-on")


def test_empty_heatmap_is_explicitly_empty() -> None:
    percent_up, median_change, total_cap, read, up_count, down_count = (
        compute_breadth([])
    )
    assert percent_up is None
    assert median_change is None
    assert total_cap is None
    assert "No crypto data" in read
    assert up_count == 0 and down_count == 0


def test_build_heatmap_keeps_coin_rows_and_source_values() -> None:
    coins = parse_markets(_payload(), top_n=25)
    heatmap = build_heatmap(
        coins, vs_currency="usd", captured_at=CAPTURED, top_n=25
    )
    payload = heatmap.as_dict()
    assert payload["vs_currency"] == "usd"
    assert payload["captured_at"] == CAPTURED.isoformat()
    assert len(payload["coins"]) == 25
    assert payload["breadth_read"]
