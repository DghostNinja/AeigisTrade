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
`EUR/USD`, `BTC/USD` and `ETH/USD` at three timeframes:

| Timeframe | Requested bars |
|---|---|
| H4 | 300 |
| M15 | 500 |
| M5 | 700 |

Candles are cached in a separate SQLite database using the production
`MarketDataStore` schema. The default cache is `aeigis_chart_cache.db` beside
`--db`. A series is refreshed from Deriv only when stale, and a failed fetch
falls back to cached bars so the dashboard still renders offline.

The production SMC multi-timeframe analysis runs over the fetched candles and
its own output is drawn on the chart:

- order block zones as shaded rectangles, colored by mitigation state,
- BOS/CHoCH events as labelled trend lines,
- fair value gaps as shaded bands,
- swing points as markers,
- the H4 equilibrium price line,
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
