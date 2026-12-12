"""SQLite market-data store — the local source of truth (spec §2, §10).

Only this module (and journal, later phases) touches SQLite. Idempotent
upserts make re-ingestion safe: writing the same candles twice never
duplicates rows and never downgrades a closed candle back to forming.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Iterable, Optional

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec, Ticker
from aeigis.contracts.timestamps import ensure_utc, now_utc
from aeigis.data.validation import DataIssue

_SCHEMA = """
CREATE TABLE IF NOT EXISTS symbols (
    venue TEXT NOT NULL,
    symbol TEXT NOT NULL,
    base_asset TEXT NOT NULL,
    quote_asset TEXT NOT NULL,
    contract_size TEXT NOT NULL,
    tick_size TEXT NOT NULL,
    tick_value TEXT NOT NULL,
    currency TEXT NOT NULL,
    min_volume TEXT,
    max_volume TEXT,
    volume_step TEXT,
    leverage TEXT,
    spread_typical TEXT,
    commission_per_lot TEXT,
    swap_long TEXT,
    swap_short TEXT,
    funding_interval_hours INTEGER,
    is_futures INTEGER NOT NULL DEFAULT 0,
    specs_verified_at TEXT NOT NULL,
    PRIMARY KEY (venue, symbol)
);

CREATE TABLE IF NOT EXISTS candles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    venue TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    open_time TEXT NOT NULL,
    open TEXT NOT NULL,
    high TEXT NOT NULL,
    low TEXT NOT NULL,
    close TEXT NOT NULL,
    volume REAL NOT NULL DEFAULT 0,
    is_closed INTEGER NOT NULL DEFAULT 0,
    tick_volume INTEGER,
    real_volume REAL,
    ingested_at TEXT NOT NULL,
    UNIQUE (venue, symbol, timeframe, open_time)
);

CREATE INDEX IF NOT EXISTS idx_candles_symbol_timeframe_open
    ON candles (symbol, timeframe, open_time);

CREATE TABLE IF NOT EXISTS tickers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    venue TEXT NOT NULL,
    symbol TEXT NOT NULL,
    bid TEXT,
    ask TEXT,
    last TEXT,
    ts TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    UNIQUE (venue, symbol, ts)
);

CREATE TABLE IF NOT EXISTS data_quality (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    venue TEXT,
    symbol TEXT,
    timeframe TEXT,
    check_name TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL,
    window_start TEXT,
    window_end TEXT
);

CREATE INDEX IF NOT EXISTS idx_data_quality_symbol_ts
    ON data_quality (symbol, ts);
"""

_UPSERT_CANDLE = """
INSERT INTO candles (
    venue, symbol, timeframe, open_time, open, high, low, close,
    volume, is_closed, tick_volume, real_volume, ingested_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (venue, symbol, timeframe, open_time) DO UPDATE SET
    open = excluded.open,
    high = excluded.high,
    low = excluded.low,
    close = excluded.close,
    volume = excluded.volume,
    is_closed = CASE WHEN excluded.is_closed = 1 THEN 1 ELSE candles.is_closed END,
    tick_volume = COALESCE(excluded.tick_volume, candles.tick_volume),
    real_volume = COALESCE(excluded.real_volume, candles.real_volume),
    ingested_at = excluded.ingested_at
"""


def _dt(value: datetime) -> str:
    return ensure_utc(value).isoformat()


class MarketDataStore:
    """SQLite access layer for instruments, candles, tickers, data quality."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    # ------------------------------------------------------------- lifecycle
    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "MarketDataStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------ instruments
    def upsert_instrument(self, spec: SymbolSpec) -> None:
        self._conn.execute(
            """
            INSERT INTO symbols (
                venue, symbol, base_asset, quote_asset, contract_size, tick_size,
                tick_value, currency, min_volume, max_volume, volume_step,
                leverage, spread_typical, commission_per_lot, swap_long,
                swap_short, funding_interval_hours, is_futures, specs_verified_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (venue, symbol) DO UPDATE SET
                base_asset = excluded.base_asset,
                quote_asset = excluded.quote_asset,
                contract_size = excluded.contract_size,
                tick_size = excluded.tick_size,
                tick_value = excluded.tick_value,
                currency = excluded.currency,
                min_volume = excluded.min_volume,
                max_volume = excluded.max_volume,
                volume_step = excluded.volume_step,
                leverage = excluded.leverage,
                spread_typical = excluded.spread_typical,
                commission_per_lot = excluded.commission_per_lot,
                swap_long = excluded.swap_long,
                swap_short = excluded.swap_short,
                funding_interval_hours = excluded.funding_interval_hours,
                is_futures = excluded.is_futures,
                specs_verified_at = excluded.specs_verified_at
            """,
            (
                spec.venue.value,
                spec.symbol,
                spec.base_asset,
                spec.quote_asset,
                str(spec.contract_size),
                str(spec.tick_size),
                str(spec.tick_value),
                spec.currency,
                str(spec.min_volume) if spec.min_volume is not None else None,
                str(spec.max_volume) if spec.max_volume is not None else None,
                str(spec.volume_step) if spec.volume_step is not None else None,
                str(spec.leverage) if spec.leverage is not None else None,
                str(spec.spread_typical) if spec.spread_typical is not None else None,
                str(spec.commission_per_lot) if spec.commission_per_lot is not None else None,
                str(spec.swap_long) if spec.swap_long is not None else None,
                str(spec.swap_short) if spec.swap_short is not None else None,
                spec.funding_interval_hours,
                1 if spec.is_futures else 0,
                _dt(spec.specs_verified_at),
            ),
        )
        self._conn.commit()

    def get_instrument(self, venue: Venue | str, symbol: str) -> Optional[SymbolSpec]:
        venue_value = venue.value if isinstance(venue, Venue) else venue
        row = self._conn.execute(
            "SELECT * FROM symbols WHERE venue = ? AND symbol = ?",
            (venue_value, symbol),
        ).fetchone()
        if row is None:
            return None
        return SymbolSpec(
            symbol=row["symbol"],
            venue=Venue(row["venue"]),
            base_asset=row["base_asset"],
            quote_asset=row["quote_asset"],
            contract_size=Decimal(row["contract_size"]),
            tick_size=Decimal(row["tick_size"]),
            tick_value=Decimal(row["tick_value"]),
            currency=row["currency"],
            min_volume=Decimal(row["min_volume"]) if row["min_volume"] else None,
            max_volume=Decimal(row["max_volume"]) if row["max_volume"] else None,
            volume_step=Decimal(row["volume_step"]) if row["volume_step"] else None,
            leverage=Decimal(row["leverage"]) if row["leverage"] else None,
            spread_typical=Decimal(row["spread_typical"]) if row["spread_typical"] else None,
            commission_per_lot=Decimal(row["commission_per_lot"]) if row["commission_per_lot"] else None,
            swap_long=Decimal(row["swap_long"]) if row["swap_long"] else None,
            swap_short=Decimal(row["swap_short"]) if row["swap_short"] else None,
            funding_interval_hours=row["funding_interval_hours"],
            is_futures=bool(row["is_futures"]),
            specs_verified_at=datetime.fromisoformat(row["specs_verified_at"]),
        )

    # --------------------------------------------------------------- candles
    def upsert_candles(self, candles: Iterable[Candle]) -> int:
        """Idempotent insert/update. Returns number of rows written."""
        written = 0
        ingested_at = _dt(now_utc())
        for candle in candles:
            cur = self._conn.execute(
                _UPSERT_CANDLE,
                (
                    candle.venue.value,
                    candle.symbol,
                    candle.timeframe.value,
                    _dt(candle.open_time),
                    str(candle.open),
                    str(candle.high),
                    str(candle.low),
                    str(candle.close),
                    candle.volume,
                    1 if candle.is_closed else 0,
                    candle.tick_volume,
                    candle.real_volume,
                    ingested_at,
                ),
            )
            written += cur.rowcount
        self._conn.commit()
        return written

    def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe | str,
        *,
        venue: Venue | str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        closed_only: bool = False,
        limit: int | None = None,
    ) -> list[Candle]:
        tf = timeframe.value if isinstance(timeframe, Timeframe) else timeframe
        clauses = ["symbol = ?", "timeframe = ?"]
        params: list[object] = [symbol, tf]
        if venue is not None:
            clauses.append("venue = ?")
            params.append(venue.value if isinstance(venue, Venue) else venue)
        if start is not None:
            clauses.append("open_time >= ?")
            params.append(_dt(start))
        if end is not None:
            clauses.append("open_time < ?")
            params.append(_dt(end))
        if closed_only:
            clauses.append("is_closed = 1")
        query = (
            f"SELECT * FROM candles WHERE {' AND '.join(clauses)} "
            "ORDER BY open_time ASC"
        )
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        rows = self._conn.execute(query, params).fetchall()
        return [self._row_to_candle(row) for row in rows]

    def get_latest_candle(
        self,
        symbol: str,
        timeframe: Timeframe | str,
        *,
        venue: Venue | str | None = None,
        closed_only: bool = True,
    ) -> Optional[Candle]:
        tf = timeframe.value if isinstance(timeframe, Timeframe) else timeframe
        clauses = ["symbol = ?", "timeframe = ?"]
        params: list[object] = [symbol, tf]
        if venue is not None:
            clauses.append("venue = ?")
            params.append(venue.value if isinstance(venue, Venue) else venue)
        if closed_only:
            clauses.append("is_closed = 1")
        row = self._conn.execute(
            f"SELECT * FROM candles WHERE {' AND '.join(clauses)} "
            "ORDER BY open_time DESC LIMIT 1",
            params,
        ).fetchone()
        return self._row_to_candle(row) if row else None

    def count_candles(
        self,
        symbol: str,
        timeframe: Timeframe | str,
        *,
        venue: Venue | str | None = None,
    ) -> int:
        tf = timeframe.value if isinstance(timeframe, Timeframe) else timeframe
        clauses = ["symbol = ?", "timeframe = ?"]
        params: list[object] = [symbol, tf]
        if venue is not None:
            clauses.append("venue = ?")
            params.append(venue.value if isinstance(venue, Venue) else venue)
        row = self._conn.execute(
            f"SELECT COUNT(*) AS n FROM candles WHERE {' AND '.join(clauses)}",
            params,
        ).fetchone()
        return int(row["n"])

    @staticmethod
    def _row_to_candle(row: sqlite3.Row) -> Candle:
        return Candle(
            symbol=row["symbol"],
            venue=Venue(row["venue"]),
            timeframe=Timeframe(row["timeframe"]),
            open_time=datetime.fromisoformat(row["open_time"]),
            open=Decimal(row["open"]),
            high=Decimal(row["high"]),
            low=Decimal(row["low"]),
            close=Decimal(row["close"]),
            volume=row["volume"],
            is_closed=bool(row["is_closed"]),
            tick_volume=row["tick_volume"],
            real_volume=row["real_volume"],
        )

    # --------------------------------------------------------------- tickers
    def upsert_ticker(self, ticker: Ticker) -> None:
        self._conn.execute(
            """
            INSERT INTO tickers (venue, symbol, bid, ask, last, ts, ingested_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (venue, symbol, ts) DO UPDATE SET
                bid = excluded.bid,
                ask = excluded.ask,
                last = excluded.last,
                ingested_at = excluded.ingested_at
            """,
            (
                ticker.venue.value,
                ticker.symbol,
                str(ticker.bid) if ticker.bid is not None else None,
                str(ticker.ask) if ticker.ask is not None else None,
                str(ticker.last) if ticker.last is not None else None,
                _dt(ticker.timestamp),
                _dt(now_utc()),
            ),
        )
        self._conn.commit()

    def get_latest_ticker(
        self, symbol: str, *, venue: Venue | str | None = None
    ) -> Optional[Ticker]:
        clauses = ["symbol = ?"]
        params: list[object] = [symbol]
        if venue is not None:
            clauses.append("venue = ?")
            params.append(venue.value if isinstance(venue, Venue) else venue)
        row = self._conn.execute(
            f"SELECT * FROM tickers WHERE {' AND '.join(clauses)} ORDER BY ts DESC LIMIT 1",
            params,
        ).fetchone()
        if row is None:
            return None
        return Ticker(
            symbol=row["symbol"],
            venue=Venue(row["venue"]),
            bid=Decimal(row["bid"]) if row["bid"] else None,
            ask=Decimal(row["ask"]) if row["ask"] else None,
            last=Decimal(row["last"]) if row["last"] else None,
            timestamp=datetime.fromisoformat(row["ts"]),
        )

    # ---------------------------------------------------------- data quality
    def record_data_issues(
        self, issues: Iterable[DataIssue], *, venue: Venue | str | None = None
    ) -> int:
        """Persist validation/freshness findings. Returns rows written."""
        venue_value = venue.value if isinstance(venue, Venue) else venue
        ts = _dt(now_utc())
        written = 0
        for issue in issues:
            self._conn.execute(
                """
                INSERT INTO data_quality (
                    ts, venue, symbol, timeframe, check_name, status, detail,
                    window_start, window_end
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    venue_value,
                    issue.symbol,
                    issue.timeframe,
                    issue.check_name,
                    issue.status.value,
                    issue.detail,
                    _dt(issue.window_start) if issue.window_start else None,
                    _dt(issue.window_end) if issue.window_end else None,
                ),
            )
            written += 1
        self._conn.commit()
        return written

    def get_data_quality(
        self,
        *,
        symbol: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[object] = []
        if symbol is not None:
            clauses.append("symbol = ?")
            params.append(symbol)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self._conn.execute(
            f"SELECT * FROM data_quality{where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(row) for row in rows]
