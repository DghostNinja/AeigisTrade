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
