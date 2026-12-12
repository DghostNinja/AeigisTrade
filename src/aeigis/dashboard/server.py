"""Live read only dashboard server built on the Python standard library.

The server renders the same self contained page as the static generator, then
answers JSON endpoints from fresh local sources:

* ``/api/overview``, ``/api/trades`` and ``/api/setups`` read the SQLite journal,
* ``/api/calendar`` fetches the Forex Factory mirror,
* ``/api/heatmap`` fetches CoinGecko,
* ``/api/candles`` reads live closed Deriv candles or the candle cache.

Each source is wrapped in a short in memory TTL cache. A failed refresh returns
the last cached value rather than an error page. Credentials stay in the server
process and are never written into the HTML or JSON payloads.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from aeigis.config.settings import load_settings
from aeigis.context.calendar import fetch_calendar_sources
from aeigis.context.heatmap import Heatmap, fetch_heatmap
from aeigis.context.service import _event_payload, _week_bounds
from aeigis.contracts.enums import Timeframe
from aeigis.contracts.timestamps import ensure_utc, now_utc
from aeigis.dashboard.charts import (
    CHART_TIMEFRAMES,
    DEFAULT_CHART_SYMBOLS,
    STRATEGY_TIMEFRAMES,
    build_chart_payload,
    default_cache_path,
    layer_config,
    load_market_candles,
)
from aeigis.dashboard.data import load_dashboard_data, resolve_db_path
from aeigis.dashboard.render import render_dashboard

DEFAULT_CACHE_TTL = 25.0
JSON_TYPE = "application/json; charset=utf-8"
HTML_TYPE = "text/html; charset=utf-8"


class TTLCache:
    """Small thread safe TTL cache that keeps the last good value."""

    def __init__(
        self,
        ttl: float = DEFAULT_CACHE_TTL,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl = float(ttl)
        self._clock = clock
        self._values: dict[str, Any] = {}
        self._stamps: dict[str, float] = {}
        self._lock = threading.Lock()

    def _lookup(self, key: str) -> Optional[tuple[Any, float]]:
        with self._lock:
            if key not in self._values:
                return None
            return self._values[key], self._clock() - self._stamps[key]

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._values[key] = value
            self._stamps[key] = self._clock()

    def resolve(
        self,
        key: str,
        fetcher: Callable[[], Any],
        *,
        fallback: Optional[Callable[[], Any]] = None,
    ) -> dict[str, Any]:
        cached = self._lookup(key)
        if cached is not None and cached[1] < self.ttl:
            return {
                "value": cached[0],
                "cached": True,
                "stale": False,
                "age_seconds": round(cached[1], 3),
            }
        try:
            value = fetcher()
            self.put(key, value)
            return {
                "value": value,
                "cached": False,
                "stale": False,
                "age_seconds": 0.0,
            }
        except Exception as exc:  # noqa: BLE001 - reported in the JSON status
            if cached is not None:
                return {
                    "value": cached[0],
                    "cached": True,
                    "stale": True,
                    "age_seconds": round(cached[1], 3),
                    "error": f"{exc.__class__.__name__}: {exc}",
                }
            if fallback is not None:
                value = fallback()
                self.put(key, value)
                return {
                    "value": value,
                    "cached": True,
                    "stale": True,
                    "age_seconds": 0.0,
                    "error": f"{exc.__class__.__name__}: {exc}",
                }
            raise


def _live_status(info: Mapping[str, Any], generated_at: str) -> dict[str, Any]:
    status = {
        "generated_at": generated_at,
        "cached": bool(info.get("cached")),
        "stale": bool(info.get("stale")),
        "age_seconds": info.get("age_seconds", 0.0),
    }
    if info.get("error"):
        status["error"] = info["error"]
    return status


class DashboardServer:
    """Serve the live dashboard page and its JSON endpoints."""

    def __init__(
        self,
        db: Optional[str | Path] = None,
        *,
        reports_dir: str | Path = "reports",
        context_db: Optional[str | Path] = None,
        session_id: Optional[str] = None,
        chart_cache: Optional[str | Path] = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        cache_ttl: float = DEFAULT_CACHE_TTL,
        symbols: Sequence[str] = DEFAULT_CHART_SYMBOLS,
        timeframes: Sequence[Timeframe] = CHART_TIMEFRAMES,
        adapter: Any = None,
        fetch_charts: bool = True,
        calendar_fetcher: Optional[Callable[[], Any]] = None,
        heatmap_fetcher: Optional[Callable[[], Any]] = None,
        settings: Any = None,
        now: Optional[Callable[[], datetime]] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.db_path = resolve_db_path(db)
        self.reports_dir = reports_dir
        self.context_db = context_db
        self.session_id = session_id
        self.chart_cache = chart_cache
        self.host = host
        self.port = int(port)
        self.symbols = tuple(symbols)
        self.timeframes = tuple(timeframes)
        self.adapter = adapter
        self.fetch_charts = bool(fetch_charts)
        self.calendar_fetcher = calendar_fetcher
        self.heatmap_fetcher = heatmap_fetcher
        self.settings = settings or load_settings()
        self._now = now or now_utc
        self.cache = TTLCache(cache_ttl, clock=clock)
        self._chart_lock = threading.Lock()
        self._httpd: Optional[ThreadingHTTPServer] = None

    def _moment(self) -> datetime:
        return ensure_utc(self._now())

    def _load_snapshot(self) -> dict[str, Any]:
        return load_dashboard_data(
            self.db_path,
            reports_dir=self.reports_dir,
            session_id=self.session_id,
            context_db=self.context_db,
            news_currencies=self.settings.news_currencies,
            heatmap_vs=self.settings.coingecko_vs,
            now=self._moment(),
        )

    def _snapshot(self) -> dict[str, Any]:
        return self.cache.resolve("journal", self._load_snapshot)

    def _cached_context(self) -> dict[str, Any]:
        return dict(self._snapshot()["value"].get("context") or {})

    # ------------------------------------------------------------------ APIs
    def overview(self) -> dict[str, Any]:
        info = self._snapshot()
        data = info["value"]
        now = self._moment().isoformat(timespec="seconds")
        return {
            "meta": data.get("meta") or {},
            "kpis": data.get("kpis") or {},
            "equity": data.get("equity") or [],
            "breakdowns": data.get("breakdowns") or {},
            "quality": data.get("quality"),
            "live": _live_status(info, now),
        }

    def trades(self) -> dict[str, Any]:
        info = self._snapshot()
        now = self._moment().isoformat(timespec="seconds")
        return {
            "trades": info["value"].get("trades") or [],
            "live": _live_status(info, now),
        }

    def setups(self) -> dict[str, Any]:
        info = self._snapshot()
        data = info["value"]
        now = self._moment().isoformat(timespec="seconds")
        return {
            "rejected": data.get("rejected") or [],
            "missed": data.get("missed") or [],
            "breakdowns": {
                "setup": (data.get("breakdowns") or {}).get("setup") or []
            },
            "live": _live_status(info, now),
        }

    def _calendar_from_events(self, events: Sequence[Any]) -> dict[str, Any]:
        moment = self._moment()
        payload = []
        for event in events:
            try:
                payload.append(
                    _event_payload(
                        event.title,
                        event.currency,
                        event.scheduled_at.isoformat(),
                        event.impact,
                        event.forecast,
                        event.previous,
                    )
                )
            except (AttributeError, TypeError, ValueError):
                continue
        week_start, week_end = _week_bounds(moment)
        major = []
        upcoming = []
        for item in payload:
            try:
                scheduled = datetime.fromisoformat(str(item["scheduled_at"]))
            except (TypeError, ValueError):
                continue
            if not item.get("is_major"):
                continue
            if week_start <= scheduled < week_end:
                major.append(item)
            if scheduled >= moment:
                upcoming.append(item)
        next_major = min(
            upcoming, key=lambda item: str(item["scheduled_at"])
        ) if upcoming else None
        return {
            "news": payload,
            "major_events": major,
            "next_major": next_major,
            "notes": [],
            "generated_at": moment.isoformat(timespec="seconds"),
        }

    def _fetch_calendar(self) -> dict[str, Any]:
        if self.calendar_fetcher is not None:
            result = self.calendar_fetcher()
        else:
            result = fetch_calendar_sources(
                currencies=self.settings.news_currencies,
                timeout=self.settings.http_timeout_seconds,
            )
        events = list(getattr(result, "events", result) or ())
        return self._calendar_from_events(events)

    def _fallback_calendar(self) -> dict[str, Any]:
        context = self._cached_context()
        return {
            "news": context.get("news") or [],
            "major_events": context.get("major_events") or [],
            "next_major": context.get("next_major"),
            "notes": list(context.get("notes") or ())
            + ["Live calendar fetch failed; showing cached rows."],
            "generated_at": self._moment().isoformat(timespec="seconds"),
        }

    def calendar(self) -> dict[str, Any]:
        info = self.cache.resolve(
            "calendar", self._fetch_calendar, fallback=self._fallback_calendar
        )
        payload = dict(info["value"])
        payload["live"] = _live_status(
            info, payload.get("generated_at") or self._moment().isoformat()
        )
        return payload

    def _heatmap_payload(self, value: Any) -> dict[str, Any]:
        if isinstance(value, Heatmap):
            heatmap = value.as_dict()
        elif hasattr(value, "as_dict"):
            heatmap = value.as_dict()
        else:
            heatmap = value
        return {
            "heatmap": heatmap,
            "notes": [],
            "generated_at": self._moment().isoformat(timespec="seconds"),
        }

    def _fetch_heatmap(self) -> dict[str, Any]:
        if self.heatmap_fetcher is not None:
            value = self.heatmap_fetcher()
        else:
            value = fetch_heatmap(
                vs_currency=self.settings.coingecko_vs,
                top_n=self.settings.heatmap_top_n,
                timeout=self.settings.http_timeout_seconds,
            )
        if isinstance(value, dict) and "heatmap" in value:
            value = value["heatmap"]
        return self._heatmap_payload(value)

    def _fallback_heatmap(self) -> dict[str, Any]:
        context = self._cached_context()
        return {
            "heatmap": context.get("heatmap"),
            "notes": list(context.get("notes") or ())
            + ["Live CoinGecko fetch failed; showing cached rows."],
            "generated_at": self._moment().isoformat(timespec="seconds"),
        }

    def heatmap(self) -> dict[str, Any]:
        info = self.cache.resolve(
            "heatmap", self._fetch_heatmap, fallback=self._fallback_heatmap
        )
        payload = dict(info["value"])
        payload["live"] = _live_status(
            info, payload.get("generated_at") or self._moment().isoformat()
        )
        return payload

    @staticmethod
    def _needed_timeframes(timeframe: Timeframe) -> tuple[Timeframe, ...]:
        """Strategy timeframes need the full H4/M15/M5 bundle; others do not."""
        if timeframe in STRATEGY_TIMEFRAMES:
            return STRATEGY_TIMEFRAMES
        return (timeframe,)

    def _candles_for_symbol(
        self, symbol: str, timeframe: Timeframe
    ) -> dict[str, Any]:
        cache_path = self.chart_cache or default_cache_path(self.db_path)
        needed = self._needed_timeframes(timeframe)
        with self._chart_lock:
            market, cache_info = load_market_candles(
                cache_path,
                symbols=[symbol],
                timeframes=needed,
                adapter=self.adapter,
                fetch=self.fetch_charts,
                now=self._moment(),
            )
            trades = self._snapshot()["value"].get("trades") or []
            return build_chart_payload(
                market,
                symbols=[symbol],
                timeframes=[timeframe],
                trades=trades,
                cache_info=cache_info,
                now=self._moment(),
            )

    def candles(
        self, symbol: Optional[str] = None, timeframe: Optional[str] = None
    ) -> dict[str, Any]:
        chosen_symbol = symbol or (self.symbols[0] if self.symbols else "")
        if not chosen_symbol:
            raise ValueError("no chart symbols are configured")
        raw = (timeframe or Timeframe.M15.value).upper()
        try:
            tf = Timeframe(raw)
        except ValueError as exc:
            allowed = sorted(item.value for item in Timeframe)
            raise ValueError(
                f"unsupported timeframe {raw}; choose one of {allowed}"
            ) from exc
        info = self.cache.resolve(
            f"candles:{chosen_symbol}:{tf.value}",
            lambda: self._candles_for_symbol(chosen_symbol, tf),
        )
        payload = info["value"]
        if chosen_symbol not in (payload.get("series") or {}):
            raise ValueError(f"no series available for {chosen_symbol}")
        series = payload["series"][chosen_symbol].get(tf.value) or {}
        now = payload.get("generated_at") or self._moment().isoformat()
        return {
            "symbol": chosen_symbol,
            "timeframe": tf.value,
            "generated_at": now,
            "bars": series.get("bars") or [],
            "overlays": series.get("overlays") or {},
            "summary": series.get("summary") or {},
            "cache": payload.get("cache") or {},
            "layers": payload.get("layers") or layer_config(),
            "live": _live_status(info, now),
        }

    def _empty_charts(self) -> dict[str, Any]:
        data = self._snapshot()["value"]
        return build_chart_payload(
            {},
            symbols=self.symbols,
            timeframes=self.timeframes,
            trades=data.get("trades") or [],
            now=self._moment(),
        )

    def render_page(self) -> str:
        info = self._snapshot()
        data = dict(info["value"])
        data["charts"] = self._empty_charts()
        meta = dict(data.get("meta") or {})
        meta["live_server"] = True
        meta["live_refresh_seconds"] = int(max(5, self.cache.ttl))
        data["meta"] = meta
        return render_dashboard(data)

    # ------------------------------------------------------------- HTTP glue
    def route(self, path: str, query: Mapping[str, list[str]]) -> tuple[int, str, bytes]:
        if path in {"/", "/index.html", "/dashboard.html"}:
            return 200, HTML_TYPE, self.render_page().encode("utf-8")
        if path == "/api/overview":
            return 200, JSON_TYPE, self._json(self.overview())
        if path == "/api/trades":
            return 200, JSON_TYPE, self._json(self.trades())
        if path == "/api/setups":
            return 200, JSON_TYPE, self._json(self.setups())
        if path == "/api/calendar":
            return 200, JSON_TYPE, self._json(self.calendar())
        if path == "/api/heatmap":
            return 200, JSON_TYPE, self._json(self.heatmap())
        if path == "/api/candles":
            symbol = (query.get("symbol") or [None])[0]
            timeframe = (query.get("tf") or query.get("timeframe") or [None])[0]
            try:
                payload = self.candles(symbol, timeframe)
            except ValueError as exc:
                return 400, JSON_TYPE, self._json({"error": str(exc)})
            return 200, JSON_TYPE, self._json(payload)
        if path == "/healthz":
            return 200, JSON_TYPE, self._json({"ok": True})
        return 404, JSON_TYPE, self._json({"error": "not found"})

    @staticmethod
    def _json(payload: Any) -> bytes:
        return json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")

    def _handler_class(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "AeigisDashboard/1.0"

            def do_GET(self) -> None:  # noqa: N802 - stdlib method name
                parsed = urllib.parse.urlparse(self.path)
                query = urllib.parse.parse_qs(parsed.query)
                try:
                    status, content_type, body = outer.route(
                        parsed.path, query
                    )
                except Exception as exc:  # noqa: BLE001 - keep the server alive
                    status = 500
                    content_type = JSON_TYPE
                    body = outer._json(
                        {"error": f"{exc.__class__.__name__}: {exc}"}
                    )
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def do_HEAD(self) -> None:  # noqa: N802 - stdlib method name
                parsed = urllib.parse.urlparse(self.path)
                query = urllib.parse.parse_qs(parsed.query)
                status, content_type, body = outer.route(parsed.path, query)
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

            def log_message(self, fmt: str, *args: Any) -> None:
                return None

        return Handler

    def build_httpd(self) -> ThreadingHTTPServer:
        httpd = ThreadingHTTPServer(
            (self.host, self.port), self._handler_class()
        )
        httpd.daemon_threads = True
        self._httpd = httpd
        return httpd

    @property
    def address(self) -> str:
        if self._httpd is not None:
            host, port = self._httpd.server_address[:2]
            return f"http://{host}:{port}"
        return f"http://{self.host}:{self.port}"

    def serve_forever(self) -> None:
        httpd = self._httpd or self.build_httpd()
        try:
            print(f"Serving live dashboard on {self.address}")
            httpd.serve_forever()
        finally:
            httpd.server_close()

    def shutdown(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="aeigis-dashboard-server",
        description="Serve the live read only dashboard and JSON endpoints.",
    )
    parser.add_argument("--db", default=None)
    parser.add_argument("--reports", default="reports")
    parser.add_argument("--context-db", default=None)
    parser.add_argument("--session", default=None)
    parser.add_argument("--chart-cache", default=None)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--cache-ttl", type=float, default=DEFAULT_CACHE_TTL)
    parser.add_argument("--no-chart-fetch", action="store_true")
    args = parser.parse_args(argv)
    server = DashboardServer(
        args.db,
        reports_dir=args.reports,
        context_db=args.context_db,
        session_id=args.session,
        chart_cache=args.chart_cache,
        host=args.host,
        port=args.port,
        cache_ttl=args.cache_ttl,
        fetch_charts=not args.no_chart_fetch,
    )
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
