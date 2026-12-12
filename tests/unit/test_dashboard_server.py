"""Live dashboard server, JSON endpoints, caching and page structure tests."""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.context.calendar import parse_events
from aeigis.context.heatmap import build_heatmap, parse_markets
from aeigis.dashboard import DEFAULT_LAYER_STATE
from aeigis.dashboard.charts import read_market_candles
from aeigis.dashboard.server import DashboardServer, TTLCache
from aeigis.data.store import MarketDataStore
from tests.unit.smc_fixtures import (
    H4_BULLISH,
    H4_START,
    M15_BOS,
    M15_START,
    SYMBOL,
    bullish_h4,
    make_series,
    m15_bos,
    m5_confirm,
)
from tests.unit.test_dashboard import _make_fixture

UTC = timezone.utc
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
CAPTURED = datetime(2026, 12, 11, 22, 0, tzinfo=UTC)
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "context"
DASH_CHARS = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")


def _calendar_fetcher():
    payload = json.loads(
        (FIXTURES / "ff_calendar_thisweek.json").read_text(encoding="utf-8")
    )
    return parse_events(payload, currencies={"USD", "EUR", "GBP", "JPY"})


def _heatmap_fetcher():
    payload = json.loads(
        (FIXTURES / "coingecko_markets.json").read_text(encoding="utf-8")
    )
    coins = parse_markets(payload, top_n=25)
    return build_heatmap(
        coins, vs_currency="usd", captured_at=CAPTURED, top_n=25
    )


def _seed_chart_cache(path: Path) -> None:
    store = MarketDataStore(str(path))
    for candles in (bullish_h4(), m15_bos(), m5_confirm()):
        store.upsert_candles(
            candle.model_copy(update={"venue": Venue.DERIV})
            for candle in candles
        )
    store.close()


def _start_server(tmp_path: Path, *, cache_ttl: float = 25.0):
    db, reports = _make_fixture(tmp_path)
    cache = tmp_path / "charts.db"
    _seed_chart_cache(cache)
    server = DashboardServer(
        db,
        reports_dir=reports,
        chart_cache=cache,
        host="127.0.0.1",
        port=0,
        cache_ttl=cache_ttl,
        symbols=(SYMBOL,),
        timeframes=(Timeframe.H4, Timeframe.M15, Timeframe.M5),
        fetch_charts=False,
        calendar_fetcher=_calendar_fetcher,
        heatmap_fetcher=_heatmap_fetcher,
        now=lambda: NOW,
    )
    httpd = server.build_httpd()
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _get(base: str, path: str) -> tuple[int, str, bytes]:
    request = urllib.request.Request(base + path)
    with urllib.request.urlopen(request, timeout=15) as response:
        return (
            response.status,
            response.headers.get_content_type(),
            response.read(),
        )


def _json_body(base: str, path: str) -> dict:
    status, content_type, body = _get(base, path)
    assert status == 200
    assert content_type == "application/json"
    return json.loads(body)


def test_ttl_cache_reuses_fresh_values_and_keeps_the_last_good_read() -> None:
    now = [0.0]
    cache = TTLCache(ttl=20.0, clock=lambda: now[0])
    calls = {"count": 0}

    def fetch():
        calls["count"] += 1
        if calls["count"] > 1:
            raise RuntimeError("source down")
        return {"value": 1}

    first = cache.resolve("key", fetch)
    assert first["cached"] is False
    now[0] = 5.0
    second = cache.resolve("key", fetch)
    assert second["cached"] is True
    assert second["stale"] is False
    assert calls["count"] == 1
    now[0] = 30.0
    third = cache.resolve("key", fetch)
    assert third["stale"] is True
    assert third["value"] == {"value": 1}
    assert "source down" in third["error"]


def test_live_server_page_and_json_endpoints(tmp_path: Path) -> None:
    server, thread = _start_server(tmp_path)
    base = server.address
    try:
        status, content_type, body = _get(base, "/")
        assert status == 200
        assert content_type == "text/html"
        html = body.decode("utf-8")
        for marker in (
            '<aside class="sidebar"',
            'data-collapsible',
            'collapse-toggle',
            'id="chartLayers"',
            'data-layer="order_blocks"',
            'data-layer="structure"',
            'data-layer="fvg"',
            'data-layer="swings"',
            'data-layer="trade"',
            'data-layer="equilibrium"',
            'href="#i-eye"',
            'href="#i-eye-off"',
            '/api/overview',
            '/api/candles',
            'aeigis-panels',
            'aeigis-chart-layers',
            'IntersectionObserver',
            'setInterval(refreshLive',
        ):
            assert marker in html
        assert "\u2013" not in html
        assert "\u2014" not in html

        overview = _json_body(base, "/api/overview")
        assert overview["kpis"]["trades"] == 3
        assert overview["meta"]["session_id"] == "fixture-session"
        assert overview["breakdowns"]["symbol"]
        assert "live" in overview

        trades = _json_body(base, "/api/trades")
        assert len(trades["trades"]) == 4
        assert trades["trades"][0]["outcome"] == "OPEN"

        setups = _json_body(base, "/api/setups")
        assert len(setups["rejected"]) == 1
        assert len(setups["missed"]) == 1
        assert setups["breakdowns"]["setup"]

        calendar = _json_body(base, "/api/calendar")
        assert len(calendar["news"]) == 74
        assert calendar["major_events"]
        assert calendar["next_major"] is not None
        assert calendar["live"]["cached"] is False

        heatmap = _json_body(base, "/api/heatmap")
        assert len(heatmap["heatmap"]["coins"]) == 25
        assert heatmap["heatmap"]["breadth_read"]
        assert heatmap["live"]["cached"] is False

        candles = _json_body(base, f"/api/candles?symbol={SYMBOL}&tf=M15")
        assert candles["symbol"] == SYMBOL
        assert candles["timeframe"] == "M15"
        assert len(candles["bars"]) == len(m15_bos())
        assert set(candles["overlays"]) == {
            "boxes",
            "segments",
            "markers",
            "priceLines",
        }
        assert candles["overlays"]["priceLines"]
        assert candles["layers"]["defaults"] == DEFAULT_LAYER_STATE
        assert isinstance(candles["bars"][0]["time"], int)
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_calendar_refresh_falls_back_to_the_last_cached_payload(tmp_path: Path) -> None:
    server, thread = _start_server(tmp_path, cache_ttl=0.0)
    try:
        first = server.calendar()
        assert first["news"]
        assert first["live"]["stale"] is False

        def broken():
            raise RuntimeError("calendar source down")

        server.calendar_fetcher = broken
        second = server.calendar()
        assert second["live"]["stale"] is True
        assert "calendar source down" in second["live"]["error"]
        assert second["news"] == first["news"]
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_candles_endpoint_rejects_unknown_timeframes(tmp_path: Path) -> None:
    db, reports = _make_fixture(tmp_path)
    server = DashboardServer(
        db,
        reports_dir=reports,
        fetch_charts=False,
        now=lambda: NOW,
    )
    status, _, body = server.route("/api/candles", {"tf": ["M2"]})
    assert status == 400
    assert "unsupported timeframe" in json.loads(body)["error"]

def test_page_and_candles_endpoint_support_full_timeframe_ladder(
    tmp_path: Path,
) -> None:
    db, reports = _make_fixture(tmp_path)
    cache = tmp_path / "charts.db"
    store = MarketDataStore(str(cache))
    store.upsert_candles(
        candle.model_copy(update={"venue": Venue.DERIV})
        for candle in make_series(Timeframe.M30, H4_BULLISH, M15_START)
    )
    store.close()
    server = DashboardServer(
        db,
        reports_dir=reports,
        chart_cache=cache,
        fetch_charts=False,
        symbols=(SYMBOL,),
        now=lambda: NOW,
    )
    try:
        html = server.render_page()
        match = re.search(
            r'<script id="dashboard-data" type="application/json">(.*?)</script>',
            html,
            re.S,
        )
        assert match is not None
        embedded = json.loads(match.group(1).replace("<\\/", "</"))
        assert embedded["charts"]["timeframes"] == [
            timeframe.value for timeframe in Timeframe
        ]
        assert embedded["charts"]["strategyTimeframes"] == ["H4", "M15", "M5"]

        status, _, body = server.route(
            "/api/candles", {"symbol": [SYMBOL], "tf": ["M30"]}
        )
        assert status == 200
        payload = json.loads(body)
        assert payload["timeframe"] == "M30"
        assert payload["bars"]
        assert payload["overlays"]["boxes"]
        assert {
            box["kind"] for box in payload["overlays"]["boxes"]
        } & {"ORDER_BLOCK", "FVG"}
        assert payload["summary"]["timeframe"] == "M30"
    finally:
        server.shutdown()



def _rows_for(timeframe: Timeframe):
    return H4_BULLISH if timeframe is Timeframe.H4 else M15_BOS


def _deriv_series(timeframe: Timeframe):
    start = H4_START if timeframe is Timeframe.H4 else M15_START
    return [
        candle.model_copy(update={"venue": Venue.DERIV})
        for candle in make_series(timeframe, _rows_for(timeframe), start)
    ]


def test_candles_serve_stale_cache_immediately_and_refresh_in_background(
    tmp_path: Path,
) -> None:
    db, reports = _make_fixture(tmp_path)
    cache = tmp_path / "charts.db"
    _seed_chart_cache(cache)

    class BlockingAdapter:
        def __init__(self) -> None:
            self.started = threading.Event()
            self.release = threading.Event()
            self.calls = 0

        def get_candles(self, symbol, timeframe, *, count=None, include_forming=False):
            self.calls += 1
            self.started.set()
            self.release.wait(3.0)
            return _deriv_series(timeframe)

    adapter = BlockingAdapter()
    stale_now = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
    server = DashboardServer(
        db,
        reports_dir=reports,
        chart_cache=cache,
        fetch_charts=True,
        adapter=adapter,
        warm_cache=False,
        symbols=(SYMBOL,),
        timeframes=(Timeframe.H4, Timeframe.M15, Timeframe.M5),
        cache_ttl=0.0,
        now=lambda: stale_now,
    )
    try:
        start = time.monotonic()
        payload = server.candles(SYMBOL, "M15")
        elapsed = time.monotonic() - start
        assert elapsed < 1.5
        assert payload["bars"]
        assert payload["live"]["cached"] is True
        assert payload["live"]["stale"] is True
        assert adapter.started.wait(1.0)
        adapter.release.set()
        for _ in range(100):
            with server._chart_refresh_lock:
                if not server._chart_refreshing:
                    break
            time.sleep(0.02)
        assert adapter.calls >= 1
    finally:
        adapter.release.set()
        server.shutdown()


def test_cold_candles_miss_fetches_with_fake_adapter(tmp_path: Path) -> None:
    db, reports = _make_fixture(tmp_path)
    cache = tmp_path / "charts.db"

    class FakeAdapter:
        def __init__(self) -> None:
            self.calls = 0

        def get_candles(self, symbol, timeframe, *, count=None, include_forming=False):
            self.calls += 1
            return _deriv_series(timeframe)

    adapter = FakeAdapter()
    server = DashboardServer(
        db,
        reports_dir=reports,
        chart_cache=cache,
        fetch_charts=True,
        adapter=adapter,
        warm_cache=False,
        symbols=(SYMBOL,),
        timeframes=(Timeframe.H4, Timeframe.M15, Timeframe.M5),
        cold_fetch_timeout=2.0,
        now=lambda: NOW,
    )
    try:
        payload = server.candles(SYMBOL, "M15")
        assert payload["bars"]
        assert payload["live"]["cached"] is False
        assert not payload["live"].get("error")
        assert adapter.calls >= 1
    finally:
        server.shutdown()


def test_cold_candles_miss_is_capped_by_timeout(tmp_path: Path) -> None:
    db, reports = _make_fixture(tmp_path)
    cache = tmp_path / "charts.db"

    class HangingAdapter:
        def __init__(self) -> None:
            self.release = threading.Event()

        def get_candles(self, symbol, timeframe, *, count=None, include_forming=False):
            self.release.wait(3.0)
            return []

    adapter = HangingAdapter()
    server = DashboardServer(
        db,
        reports_dir=reports,
        chart_cache=cache,
        fetch_charts=True,
        adapter=adapter,
        warm_cache=False,
        symbols=(SYMBOL,),
        timeframes=(Timeframe.H4, Timeframe.M15, Timeframe.M5),
        cold_fetch_timeout=0.05,
        now=lambda: NOW,
    )
    try:
        start = time.monotonic()
        payload = server.candles(SYMBOL, "M15")
        elapsed = time.monotonic() - start
        assert elapsed < 1.0
        assert payload["bars"] == []
        assert payload["live"]["cached"] is False
        assert "timed out" in (payload["live"].get("error") or "").lower()
    finally:
        adapter.release.set()
        server.shutdown()


def test_warm_chart_cache_prefetches_the_requested_ladder(tmp_path: Path) -> None:
    db, reports = _make_fixture(tmp_path)
    cache = tmp_path / "charts.db"

    class FakeAdapter:
        def __init__(self) -> None:
            self.calls: list[tuple[str, Timeframe]] = []

        def get_candles(self, symbol, timeframe, *, count=None, include_forming=False):
            self.calls.append((symbol, timeframe))
            return _deriv_series(timeframe)

    adapter = FakeAdapter()
    server = DashboardServer(
        db,
        reports_dir=reports,
        chart_cache=cache,
        fetch_charts=True,
        adapter=adapter,
        warm_cache=False,
        symbols=(SYMBOL,),
        now=lambda: NOW,
    )
    try:
        info = server.warm_chart_cache(
            symbols=(SYMBOL,),
            timeframes=(Timeframe.M15, Timeframe.H4),
        )
        assert info["fetched"] == 2
        assert set(adapter.calls) == {
            (SYMBOL, Timeframe.M15),
            (SYMBOL, Timeframe.H4),
        }
        market, _ = read_market_candles(
            cache,
            symbols=[SYMBOL],
            timeframes=(Timeframe.M15, Timeframe.H4),
            now=NOW,
        )
        assert market[(SYMBOL, Timeframe.M15)]
        assert market[(SYMBOL, Timeframe.H4)]
    finally:
        server.shutdown()


def test_dashboard_client_has_loading_latest_wins_and_touch_states(
    tmp_path: Path,
) -> None:
    db, reports = _make_fixture(tmp_path)
    server = DashboardServer(
        db,
        reports_dir=reports,
        fetch_charts=False,
        symbols=(SYMBOL,),
        timeframes=(Timeframe.H4, Timeframe.M15, Timeframe.M5),
        now=lambda: NOW,
    )
    html = server.render_page()
    for marker in (
        "AbortController",
        "candleRequestSeq",
        "Loading ",
        "setChartLoading",
        "Could not load ",
        "syncChartControls",
        "updateChartActiveStates",
        "touch-action: manipulation",
        "touch-action: pan-x",
        "min-height: 40px",
        "aria-busy",
    ):
        assert marker in html
    for char in DASH_CHARS:
        assert char not in html
