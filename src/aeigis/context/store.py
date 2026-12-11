"""SQLite storage for cached economic events and crypto heatmap snapshots.

Writes are idempotent. The same event or the same snapshot captured at the same
timestamp upserts in place, so running the collector repeatedly never duplicates
rows. Read helpers open the database in read-only mode for the dashboard.
"""
from __future__ import annotations

import sqlite3
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from aeigis.context.explanations import classify_major
from aeigis.contracts.timestamps import ensure_utc, now_utc
from aeigis.risk.news import NewsEvent

NEWS_SOURCE = "forexfactory-faireconomy"
CRYPTO_SOURCE = "coingecko"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS news_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    currency TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    impact TEXT NOT NULL,
    forecast TEXT NOT NULL DEFAULT '',
    previous TEXT NOT NULL DEFAULT '',
    is_major INTEGER NOT NULL DEFAULT 0,
    major_kind TEXT,
    fetched_at TEXT NOT NULL,
    UNIQUE (source, currency, title, scheduled_at)
);

CREATE INDEX IF NOT EXISTS idx_news_events_scheduled
    ON news_events (scheduled_at);
CREATE INDEX IF NOT EXISTS idx_news_events_currency
    ON news_events (currency, scheduled_at);

CREATE TABLE IF NOT EXISTS crypto_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    vs_currency TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    top_n INTEGER NOT NULL,
    coins_count INTEGER NOT NULL,
    percent_up REAL,
    median_change_24h REAL,
    total_market_cap REAL,
    breadth_read TEXT NOT NULL,
    UNIQUE (source, vs_currency, captured_at)
);

CREATE INDEX IF NOT EXISTS idx_crypto_snapshots_time
    ON crypto_snapshots (vs_currency, captured_at);

CREATE TABLE IF NOT EXISTS crypto_coins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    vs_currency TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    coin_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    name TEXT NOT NULL,
    market_cap_rank INTEGER,
    current_price REAL,
    market_cap REAL,
    change_24h REAL,
    UNIQUE (source, vs_currency, captured_at, coin_id)
);

CREATE INDEX IF NOT EXISTS idx_crypto_coins_snapshot
    ON crypto_coins (vs_currency, captured_at, market_cap_rank);
"""


def _connect_readonly(path: str | Path) -> Optional[sqlite3.Connection]:
    location = Path(path).expanduser()
    if not location.exists():
        return None
    uri_path = urllib.parse.quote(location.resolve().as_posix(), safe="/:")
    conn = sqlite3.connect(f"file:{uri_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


class ContextStore:
    """Read/write SQLite store for the market-context tables."""

    def __init__(self, db_path: str, *, read_only: bool = False) -> None:
        self.db_path = db_path
        self.read_only = read_only
        if read_only:
            conn = _connect_readonly(db_path)
            if conn is None:
                raise FileNotFoundError(f"context database not found: {db_path}")
            self._conn = conn
            return
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "ContextStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def upsert_news_events(
        self,
        events: Iterable[NewsEvent],
        *,
        fetched_at: Optional[datetime] = None,
        source: str = NEWS_SOURCE,
    ) -> int:
        stamp = ensure_utc(fetched_at or now_utc()).isoformat()
        items = list(events)
        for event in items:
            kind = classify_major(event.title, event.currency)
            self._conn.execute(
                """
                INSERT INTO news_events (
                    source, title, currency, scheduled_at, impact, forecast,
                    previous, is_major, major_kind, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (source, currency, title, scheduled_at) DO UPDATE SET
                    impact = excluded.impact,
                    forecast = excluded.forecast,
                    previous = excluded.previous,
                    is_major = excluded.is_major,
                    major_kind = excluded.major_kind,
                    fetched_at = excluded.fetched_at
                """,
                (
                    source,
                    event.title,
                    event.currency,
                    ensure_utc(event.scheduled_at).isoformat(),
                    event.impact,
                    event.forecast,
                    event.previous,
                    1 if kind else 0,
                    kind,
                    stamp,
                ),
            )
        self._conn.commit()
        return len(items)

    def upsert_heatmap(
        self,
        heatmap,
        *,
        captured_at: Optional[datetime] = None,
        source: str = CRYPTO_SOURCE,
    ) -> int:
        stamp = ensure_utc(captured_at or heatmap.captured_at).isoformat()
        self._conn.execute(
            """
            INSERT INTO crypto_snapshots (
                source, vs_currency, captured_at, top_n, coins_count,
                percent_up, median_change_24h, total_market_cap, breadth_read
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (source, vs_currency, captured_at) DO UPDATE SET
                top_n = excluded.top_n,
                coins_count = excluded.coins_count,
                percent_up = excluded.percent_up,
                median_change_24h = excluded.median_change_24h,
                total_market_cap = excluded.total_market_cap,
                breadth_read = excluded.breadth_read
            """,
            (
                source,
                heatmap.vs_currency,
                stamp,
                heatmap.top_n,
                len(heatmap.coins),
                heatmap.percent_up,
                heatmap.median_change_24h,
                heatmap.total_market_cap,
                heatmap.breadth_read,
            ),
        )
        for coin in heatmap.coins:
            self._conn.execute(
                """
                INSERT INTO crypto_coins (
                    source, vs_currency, captured_at, coin_id, symbol, name,
                    market_cap_rank, current_price, market_cap, change_24h
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (source, vs_currency, captured_at, coin_id)
                DO UPDATE SET
                    symbol = excluded.symbol,
                    name = excluded.name,
                    market_cap_rank = excluded.market_cap_rank,
                    current_price = excluded.current_price,
                    market_cap = excluded.market_cap,
                    change_24h = excluded.change_24h
                """,
                (
                    source,
                    heatmap.vs_currency,
                    stamp,
                    coin.coin_id,
                    coin.symbol,
                    coin.name,
                    coin.market_cap_rank,
                    coin.current_price,
                    coin.market_cap,
                    coin.change_24h,
                ),
            )
        self._conn.commit()
        return len(heatmap.coins)

    def get_news_events(
        self, currencies: Optional[Iterable[str]] = None
    ) -> list[dict[str, object]]:
        wanted = [
            str(code).strip().upper()
            for code in (currencies or ())
            if str(code).strip()
        ]
        if wanted:
            placeholders = ",".join("?" for _ in wanted)
            rows = self._conn.execute(
                f"""
                SELECT * FROM news_events
                WHERE currency IN ({placeholders})
                ORDER BY scheduled_at, currency, title
                """,
                wanted,
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM news_events ORDER BY scheduled_at, currency, title"
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_heatmap(self, vs_currency: str = "usd") -> Optional[dict[str, object]]:
        row = self._conn.execute(
            """
            SELECT * FROM crypto_snapshots
            WHERE vs_currency = ?
            ORDER BY captured_at DESC, id DESC
            LIMIT 1
            """,
            (str(vs_currency).strip().lower(),),
        ).fetchone()
        return dict(row) if row is not None else None

    def get_coins(
        self,
        *,
        vs_currency: str,
        captured_at: str,
        source: str = CRYPTO_SOURCE,
    ) -> list[dict[str, object]]:
        rows = self._conn.execute(
            """
            SELECT * FROM crypto_coins
            WHERE source = ? AND vs_currency = ? AND captured_at = ?
            ORDER BY market_cap_rank, coin_id
            """,
            (source, str(vs_currency).strip().lower(), captured_at),
        ).fetchall()
        return [dict(row) for row in rows]

    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for label, table in (
            ("news_events", "news_events"),
            ("crypto_snapshots", "crypto_snapshots"),
            ("crypto_coins", "crypto_coins"),
        ):
            row = self._conn.execute(
                f"SELECT COUNT(*) AS n FROM {table}"
            ).fetchone()
            result[label] = int(row["n"])
        return result


def read_news_events(
    db_path: str | Path,
    currencies: Optional[Iterable[str]] = None,
) -> list[dict[str, object]]:
    """Read cached news rows without writing or creating the database."""
    conn = _connect_readonly(db_path)
    if conn is None:
        return []
    try:
        if not _table_exists(conn, "news_events"):
            return []
        wanted = [
            str(code).strip().upper()
            for code in (currencies or ())
            if str(code).strip()
        ]
        if wanted:
            placeholders = ",".join("?" for _ in wanted)
            rows = conn.execute(
                f"""
                SELECT * FROM news_events
                WHERE currency IN ({placeholders})
                ORDER BY scheduled_at, currency, title
                """,
                wanted,
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM news_events ORDER BY scheduled_at, currency, title"
            ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def read_latest_heatmap(
    db_path: str | Path, vs_currency: str = "usd"
) -> tuple[Optional[dict[str, object]], list[dict[str, object]]]:
    """Return the newest snapshot and its coin rows without writing."""
    conn = _connect_readonly(db_path)
    if conn is None:
        return None, []
    try:
        if not _table_exists(conn, "crypto_snapshots"):
            return None, []
        row = conn.execute(
            """
            SELECT * FROM crypto_snapshots
            WHERE vs_currency = ?
            ORDER BY captured_at DESC, id DESC
            LIMIT 1
            """,
            (str(vs_currency).strip().lower(),),
        ).fetchone()
        if row is None:
            return None, []
        snapshot = dict(row)
        coins: list[dict[str, object]] = []
        if _table_exists(conn, "crypto_coins"):
            coin_rows = conn.execute(
                """
                SELECT * FROM crypto_coins
                WHERE source = ? AND vs_currency = ? AND captured_at = ?
                ORDER BY market_cap_rank, coin_id
                """,
                (
                    snapshot["source"],
                    snapshot["vs_currency"],
                    snapshot["captured_at"],
                ),
            ).fetchall()
            coins = [dict(coin) for coin in coin_rows]
        return snapshot, coins
    finally:
        conn.close()


def load_news_events(
    db_path: str | Path,
    currencies: Optional[Iterable[str]] = None,
) -> list[NewsEvent]:
    """Load cached rows as deterministic ``NewsEvent`` inputs for the risk engine."""
    rows = read_news_events(db_path, currencies)
    events: list[NewsEvent] = []
    for row in rows:
        try:
            events.append(
                NewsEvent(
                    title=str(row.get("title") or ""),
                    currency=str(row.get("currency") or ""),
                    scheduled_at=datetime.fromisoformat(
                        str(row.get("scheduled_at") or "")
                    ),
                    impact=str(row.get("impact") or "Low"),
                    forecast=str(row.get("forecast") or ""),
                    previous=str(row.get("previous") or ""),
                )
            )
        except (TypeError, ValueError):
            continue
    return events
