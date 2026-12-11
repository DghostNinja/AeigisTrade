# Read only dashboard

Generates one self contained `dashboard.html` from the local SQLite forward
journal plus `reports/*.json`. It uses only the Python standard library, opens
the journal read only, and places no orders.

Run from the repository root:

```bash
.venv/bin/python -m aeigis.dashboard --db data/paper3d.db --out dashboard.html
```

If `--db` is omitted, the generator uses `data/paper3d.db` when present, then
falls back to `AEIGIS_DB_PATH`. Use `--reports` to point at another report
directory and `--session` to select a specific session id.

The HTML embeds the data as JSON, loads Chart.js from a CDN, and falls back to
inline SVG charts when the CDN is unavailable. It is dark by default with a
light theme toggle.
