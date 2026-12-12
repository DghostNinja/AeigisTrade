# Read only dashboard

Generates one self contained `dashboard.html` from the local SQLite forward
journal, `reports/*.json` and the cached market-context tables. It opens the
databases read only and places no orders.

Run from the repository root:

```bash
.venv/bin/python -m aeigis.dashboard --db data/paper3d.db --out dashboard.html
```

Fetch fresh calendar and crypto data first, then render:

```bash
.venv/bin/python -m aeigis.dashboard --db data/paper3d.db --fetch \
  --out dashboard.html
```

Or use the context collector directly:

```bash
.venv/bin/python -m aeigis.context collect --db data/paper3d.db \
  --out dashboard.html --index index.html
```

If `--db` is omitted, the generator uses `data/paper3d.db` when present, then
falls back to `AEIGIS_DB_PATH`. Use `--reports` to point at another report
directory, `--session` to select a specific session id and `--context-db` to
read market-context tables from a different database.

The HTML embeds the data as JSON, loads Chart.js from a CDN, and falls back to
inline SVG charts when the CDN is unavailable. It is dark by default with a
light theme toggle. The market-context panels show the major-event countdown,
the chronological economic calendar with curated explanations, and the
top-coin crypto heatmap with a breadth read.

## Live candlestick charts

The generator fetches closed candles from the Deriv market-data adapter for
`EUR/USD`, `BTC/USD` and `ETH/USD` across the full technical-analysis ladder:

| Timeframe | Requested bars |
|---|---|
| M1 | 700 |
| M3 | 700 |
| M5 | 700 |
| M10 | 650 |
| M15 | 500 |
| M30 | 500 |
| H1 | 450 |
| H2 | 350 |
| H4 | 300 |
| H8 | 300 |
| D1 | 300 |

Deriv accepts every granularity in this ladder (60 to 86400 seconds). Candles
are cached per symbol and timeframe in a separate SQLite database using the
production `MarketDataStore` schema. The default cache is
`aeigis_chart_cache.db` beside `--db`. A series is refreshed from Deriv only
when stale, and a failed fetch falls back to cached bars so the dashboard still
renders offline.

The production SMC multi-timeframe analysis still runs for the strategy
timeframes H4/M15/M5 and keeps its existing setup overlay. Every timeframe,
including the new ladder steps, also gets its own single-timeframe structure
computed from that timeframe's closed candles with the same SMC engine:

- order block zones as shaded rectangles, colored by mitigation state,
- BOS/CHoCH events as labelled trend lines,
- fair value gaps as shaded bands (off by default),
- swing points as markers (on by default for non-strategy timeframes),
- the H4 equilibrium price line on the strategy H4 chart,
- the latest journal trade entry, stop and target as price lines plus an entry
  marker.

Shaded boxes and trend lines are drawn on a canvas layer using Lightweight
Charts `timeToCoordinate` and `priceToCoordinate`, so they pan and zoom with the
candles. Candles, markers and price lines use the native series APIs.

TradingView Lightweight Charts is vendored for offline use:

```bash
.venv/bin/python scripts/vendor_lightweight_charts.py
```

The standalone library is committed at
`src/aeigis/dashboard/assets/lightweight-charts.standalone.production.js` and
inlined into the generated HTML. No CDN or network connection is needed for the
candlestick charts.

Skip charts with `--no-charts`, force cache-only rendering with
`--no-chart-fetch`, or choose another cache with `--chart-cache PATH`.

## Live server and JSON endpoints

Serve the page and live JSON from the same standard library HTTP server:

```bash
.venv/bin/python -m aeigis.dashboard --serve --db data/paper3d.db \
  --port 8765 --cache-ttl 25
```

Open `http://127.0.0.1:8765/`. The page loads the embedded fallback payload,
then fetches these endpoints on load and every 45 seconds:

| Endpoint | Fresh source |
|---|---|
| `/api/overview` | SQLite journal session, metrics, equity and quality |
| `/api/trades` | SQLite `forward_paper_trades` |
| `/api/setups` | SQLite rejected decisions and missed setups |
| `/api/calendar` | Forex Factory via the faireconomy mirror |
| `/api/heatmap` | CoinGecko markets API |
| `/api/candles?symbol=EUR/USD&tf=M15` | Deriv closed candles or the candle cache |

Every source read goes through a short in-memory TTL cache. The default is 25
seconds, controlled by `--cache-ttl`. A failed refresh returns the last cached
payload with `live.stale` set, so a network outage does not blank the page.
Calendar and heatmap fall back to the cached SQLite context when no live value
has been read yet. Deriv credentials stay in the server process and are never
sent to the browser. Use `--no-chart-fetch` to keep the candle endpoint on the
local cache only.

The page has a sticky sidebar nav with active section highlighting. Every major
section is collapsible through its chevron button, and open or closed state is
stored in `localStorage` under `aeigis-panels`. Timeframe tabs show the full
ladder and scroll horizontally on narrow screens; switching a tab fetches that
timeframe's candles on demand. The chart layer control has an eye or eye-off
button for Order Blocks, BOS/CHoCH, FVG, Swing points, Trade levels and
Equilibrium. Layer state is stored under `aeigis-chart-layers`. Clean defaults
show trade levels, BOS/CHoCH and the newest order block; non-strategy
timeframes also show swing points by default. FVG and older order blocks stay
hidden until the user turns them on. Filtering happens in the browser, so
toggling a layer does not refetch or rebuild the chart data.
