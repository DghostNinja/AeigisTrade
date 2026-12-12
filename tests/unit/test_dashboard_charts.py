"""Dashboard candlestick payload and SMC overlay mapping tests."""
from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.dashboard import (
    build_chart_bars,
    build_chart_payload,
    generate_dashboard,
    load_dashboard_data,
    load_market_candles,
    overlays_from_annotations,
    overlays_from_bundle,
    render_dashboard,
)
from aeigis.data.store import MarketDataStore
from aeigis.smc import analyze, build_annotations
from tests.unit.smc_fixtures import (
    AS_OF,
    M15_BOS,
    M15_START,
    SYMBOL,
    bullish_h4,
    cfg,
    make_series,
    m15_bos,
    m5_confirm,
)
from tests.unit.test_dashboard import _make_fixture

DASH_CHARS = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")


def _bundle():
    return analyze(
        SYMBOL, bullish_h4(), m15_bos(), m5_confirm(), cfg(), as_of=AS_OF
    )


def test_build_chart_bars_sorts_dedupes_and_drops_forming() -> None:
    candles = m15_bos()
    forming = candles[-1].model_copy(
        update={
            "open_time": candles[-1].open_time + Timeframe.M15.duration,
            "is_closed": False,
        }
    )
    bars = build_chart_bars([*candles, forming])
    assert len(bars) == len(candles)
    assert [bar["time"] for bar in bars] == sorted(bar["time"] for bar in bars)
    assert bars[0]["time"] == int(M15_START.timestamp())
    assert set(bars[0]) == {
        "time",
        "open",
        "high",
        "low",
        "close",
        "volume",
    }
    assert bars[0]["high"] >= bars[0]["low"]


def test_annotations_map_to_boxes_markers_and_price_lines() -> None:
    annotations = build_annotations(_bundle())
    overlays = overlays_from_annotations(annotations)

    assert overlays["boxes"]
    order_block = next(
        box for box in overlays["boxes"] if box["kind"] == "ORDER_BLOCK"
    )
    assert order_block["high"] > order_block["low"]
    assert order_block["startTime"] < order_block["endTime"]
    assert order_block["status"] in {
        "FRESH",
        "PARTIALLY_MITIGATED",
        "FULLY_MITIGATED",
        "INVALIDATED",
    }

    kinds = {marker["kind"] for marker in overlays["markers"]}
    assert "BOS" in kinds
    assert "SETUP" in kinds
    assert all(marker["time"] for marker in overlays["markers"])
    assert any(line["kind"] == "EQUILIBRIUM" for line in overlays["priceLines"])


def test_bundle_overlays_include_structures_and_trade_lines() -> None:
    bundle = _bundle()
    overlays = overlays_from_bundle(bundle)
    assert any(box["kind"] == "ORDER_BLOCK" for box in overlays["boxes"])
    assert any(segment["kind"] == "BOS" for segment in overlays["segments"])
    assert all(
        segment["label"] in {"BOS", "CHoCH"} for segment in overlays["segments"]
    )
    assert any(marker["kind"] == "SWING" for marker in overlays["markers"])

    trade = {
        "symbol": SYMBOL,
        "side": "LONG",
        "entry": "1.1050",
        "stop": "1.1000",
        "target": "1.1100",
        "time": M15_START.isoformat(),
        "timeframe": "M15",
    }
    market = {
        (SYMBOL, Timeframe.H4): bullish_h4(),
        (SYMBOL, Timeframe.M15): m15_bos(),
        (SYMBOL, Timeframe.M5): m5_confirm(),
    }
    payload = build_chart_payload(
        market,
        symbols=[SYMBOL],
        trades=[trade],
        config=cfg(),
        now=AS_OF,
    )
    assert payload["default"] == {"symbol": SYMBOL, "timeframe": "M15"}
    series = payload["series"][SYMBOL]["M15"]
    titles = {line["title"] for line in series["overlays"]["priceLines"]}
    assert {"Entry", "SL", "TP"} <= titles
    assert any(
        marker["kind"] == "TRADE_ENTRY"
        for marker in series["overlays"]["markers"]
    )


def test_dashboard_embeds_chart_container_data_and_vendored_library(
    tmp_path: Path,
) -> None:
    db, reports = _make_fixture(tmp_path)
    data = load_dashboard_data(db, reports_dir=reports)
    market = {
        (SYMBOL, Timeframe.H4): bullish_h4(),
        (SYMBOL, Timeframe.M15): m15_bos(),
        (SYMBOL, Timeframe.M5): m5_confirm(),
    }
    data["charts"] = build_chart_payload(
        market,
        symbols=[SYMBOL],
        trades=data["trades"],
        config=cfg(),
        now=AS_OF,
    )
    html = render_dashboard(data)

    assert 'id="chartStage"' in html
    assert 'id="chartSymbols"' in html
    assert 'id="chartTimeframes"' in html
    assert ">Charts</h2>" in html
    assert "LightweightCharts" in html
    assert "lightweight-charts-vendored" in html
    assert "cdn.jsdelivr.net/npm/lightweight-charts" not in html
    for char in DASH_CHARS:
        assert char not in html

    match = re.search(
        r'<script id="dashboard-data" type="application/json">(.*?)</script>',
        html,
        re.S,
    )
    assert match is not None
    embedded = json.loads(match.group(1).replace("<\\/", "</"))
    series = embedded["charts"]["series"][SYMBOL]
    assert len(series["M15"]["bars"]) == len(m15_bos())
    assert series["M15"]["overlays"]["boxes"]
    assert series["M15"]["overlays"]["segments"]
    assert series["M15"]["overlays"]["priceLines"]

    out = tmp_path / "dashboard.html"
    path = generate_dashboard(data, out)
    assert path.read_text(encoding="utf-8") == html


def test_stale_chart_defaults_fall_back_to_m15() -> None:
    market = {
        (SYMBOL, Timeframe.H4): bullish_h4(),
        (SYMBOL, Timeframe.M15): m15_bos(),
        (SYMBOL, Timeframe.M5): m5_confirm(),
    }
    payload = build_chart_payload(
        market,
        symbols=[SYMBOL],
        trades=[
            {
                "symbol": SYMBOL,
                "side": "LONG",
                "time": AS_OF.isoformat(),
                "timeframe": "M2",
            }
        ],
        config=cfg(),
        now=AS_OF + timedelta(minutes=5),
    )
    assert payload["default"] == {"symbol": SYMBOL, "timeframe": "M15"}


def test_cached_candles_are_reused_when_deriv_is_offline(tmp_path: Path) -> None:
    cache = tmp_path / "charts.db"
    store = MarketDataStore(str(cache))
    store.upsert_candles(
        candle.model_copy(update={"venue": Venue.DERIV}) for candle in m15_bos()
    )
    store.close()

    class OfflineAdapter:
        def get_candles(self, *args, **kwargs):
            raise RuntimeError("network down")

    market, info = load_market_candles(
        cache,
        symbols=[SYMBOL],
        timeframes=[Timeframe.M15],
        adapter=OfflineAdapter(),
        fetch=True,
        now=AS_OF + timedelta(hours=2),
    )
    candles = market[(SYMBOL, Timeframe.M15)]
    assert len(candles) == len(m15_bos())
    assert info["errors"]
    assert info["reused"] == 1

def test_single_timeframe_overlays_are_built_for_new_ladder() -> None:
    candles = make_series(Timeframe.M30, M15_BOS, M15_START)
    payload = build_chart_payload(
        {(SYMBOL, Timeframe.M30): candles},
        symbols=[SYMBOL],
        timeframes=[Timeframe.M30],
        config=cfg(),
        now=AS_OF,
    )
    series = payload["series"][SYMBOL]["M30"]
    assert len(series["bars"]) == len(candles)
    assert any(box["kind"] == "ORDER_BLOCK" for box in series["overlays"]["boxes"])
    assert any(
        segment["kind"] in {"BOS", "CHOCH"}
        for segment in series["overlays"]["segments"]
    )
    assert any(
        marker["kind"] == "SWING" for marker in series["overlays"]["markers"]
    )
    assert series["summary"]["timeframe"] == "M30"
    assert series["summary"]["trend"] == "BULLISH"


def test_payload_and_markup_include_full_timeframe_ladder(tmp_path: Path) -> None:
    ladder = [
        "M1",
        "M3",
        "M5",
        "M10",
        "M15",
        "M30",
        "H1",
        "H2",
        "H4",
        "H8",
        "D1",
    ]
    market = {
        (SYMBOL, Timeframe.H4): bullish_h4(),
        (SYMBOL, Timeframe.M15): m15_bos(),
        (SYMBOL, Timeframe.M5): m5_confirm(),
    }
    payload = build_chart_payload(
        market,
        symbols=[SYMBOL],
        trades=[],
        config=cfg(),
        now=AS_OF,
    )
    assert payload["timeframes"] == ladder
    assert payload["strategyTimeframes"] == ["H4", "M15", "M5"]

    db, reports = _make_fixture(tmp_path)
    data = load_dashboard_data(db, reports_dir=reports)
    data["charts"] = payload
    html = render_dashboard(data)
    assert "data-chart-timeframe" in html
    assert "chart-scroll" in html
    match = re.search(
        r'<script id="dashboard-data" type="application/json">(.*?)</script>',
        html,
        re.S,
    )
    assert match is not None
    embedded = json.loads(match.group(1).replace("<\\/", "</"))
    assert embedded["charts"]["timeframes"] == ladder

