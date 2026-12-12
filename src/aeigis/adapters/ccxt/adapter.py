"""CCXT adapter: exchange-agnostic crypto OHLCV/ticker/spec access.

Public market data needs no API keys. The exchange instance can be injected
for offline unit tests. Rate limiting: ccxt enableRateLimit plus jittered
backoff on transient network errors; typed errors on failure.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

try:  # optional extra: the core install intentionally has no ccxt
    import ccxt
except ImportError:  # pragma: no cover - exercised in the core-only install
    ccxt = None

from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)
from aeigis.adapters.retry import with_retries
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec, Ticker
from aeigis.contracts.timestamps import ensure_utc, now_utc

CCXT_INSTALL_HINT = (
    "CCXT support is not installed; install with: pip install -e .[ccxt]"
)


def ccxt_available() -> bool:
    """True only when the optional ccxt dependency is importable."""
    return ccxt is not None


def _dec(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise VenueRequestError(f"non-decimal numeric from venue: {value!r}") from exc


def _precision_to_tick(value: Any) -> Optional[Decimal]:
    """ccxt precision is either a tick size (0.01) or decimal places (8)."""
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    if num >= 1:  # decimal-places mode
        return Decimal(1).scaleb(-int(num))
    return Decimal(str(value))


def ms_to_utc(ms: Optional[int]) -> Optional[datetime]:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


class CcxtAdapter:
    """MarketDataAdapter over any ccxt exchange (spot + futures markets)."""

    venue = Venue.CCXT

    def __init__(
        self,
        exchange_id: str = "binance",
        *,
        api_key: str | None = None,
        api_secret: str | None = None,
        timeout_ms: int = 15_000,
        max_retries: int = 3,
        exchange: Any | None = None,
    ) -> None:
        if exchange is not None:
            self._exchange = exchange
        else:
            if ccxt is None:
                raise VenueRequestError(CCXT_INSTALL_HINT)
            if not hasattr(ccxt, exchange_id):
                raise VenueRequestError(f"unknown ccxt exchange: {exchange_id!r}")
            exchange_class = getattr(ccxt, exchange_id)
            self._exchange = exchange_class(
                {
                    "apiKey": api_key or "",
                    "secret": api_secret or "",
                    "timeout": timeout_ms,
                    "enableRateLimit": True,
                }
            )
        self._exchange_id = getattr(self._exchange, "id", exchange_id)
        self._max_retries = max_retries

    # ------------------------------------------------------------- plumbing
    def _call(self, method: str, *args: Any, **kwargs: Any) -> Any:
        fn = getattr(self._exchange, method)

        def call() -> Any:
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                if ccxt is None:
                    raise
                if isinstance(exc, ccxt.AuthenticationError):
                    raise AdapterAuthError(
                        f"{self._exchange_id}: authentication rejected on {method}"
                    ) from exc
                if isinstance(exc, ccxt.ArgumentsRequired):
                    raise VenueRequestError(f"{self._exchange_id}: {exc}") from exc
                if isinstance(exc, ccxt.BadSymbol):
                    raise VenueRequestError(
                        f"{self._exchange_id}: bad symbol: {exc}"
                    ) from exc
                # Must precede NetworkError: RateLimitExceeded subclasses it.
                if isinstance(exc, ccxt.RateLimitExceeded):
                    raise VenueRequestError(
                        f"{self._exchange_id}: rate limited on {method}",
                        status_code=429,
                    ) from exc
                if isinstance(exc, ccxt.ExchangeError):
                    raise VenueRequestError(
                        f"{self._exchange_id}: {type(exc).__name__}: {exc}"
                    ) from exc
                if isinstance(exc, ccxt.NetworkError):
                    raise ConnectionError(str(exc)) from exc  # handled below
                raise

        # with_retries converts exhausted transient failures into
        # DataUnavailableError / RateLimitError; auth/venue errors propagate.
        return with_retries(
            call,
            max_retries=self._max_retries,
            what=f"ccxt {self._exchange_id}.{method}",
        )

    def load_markets(self) -> dict[str, Any]:
        return self._call("load_markets")

    # --------------------------------------------------------------- candles
    def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        count: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        include_forming: bool = True,
    ) -> list[Candle]:
        count = count or 100
        limit = min(count, 1000)

        if start is None:
            rows: list[list[Any]] = list(
                self._call("fetch_ohlcv", symbol, timeframe.ccxt_code, None, limit)
            )
        else:
            since_ms = int(ensure_utc(start).timestamp() * 1000)
            rows = []
            while len(rows) < count:
                batch = self._call(
                    "fetch_ohlcv", symbol, timeframe.ccxt_code, since_ms, limit
                )
                if not batch:
                    break  # venue exhausted history
                rows.extend(batch)
                next_since = int(batch[-1][0]) + 1
                if next_since <= since_ms:
                    break  # venue not advancing; avoid infinite loop
                since_ms = next_since

        if not rows:
            raise DataUnavailableError(f"no OHLCV returned for {symbol} via ccxt")

        end_dt = ensure_utc(end) if end is not None else None
        start_dt = ensure_utc(start) if start is not None else None

        seen: set[int] = set()
        unique: list[list[Any]] = []
        for row in sorted(rows, key=lambda r: int(r[0])):
            key = int(row[0])
            if key in seen:
                continue
            seen.add(key)
            open_time = datetime.fromtimestamp(key / 1000, tz=timezone.utc)
            if start_dt is not None and open_time < start_dt:
                continue
            if end_dt is not None and open_time >= end_dt:
                continue
            unique.append(row)

        now = now_utc()
        candles: list[Candle] = []
        for row in unique:
            open_time = datetime.fromtimestamp(int(row[0]) / 1000, tz=timezone.utc)
            is_closed = open_time + timeframe.duration <= now
            candle = Candle(
                symbol=symbol,
                venue=Venue.CCXT,
                timeframe=timeframe,
                open_time=open_time,
                open=Decimal(str(row[1])),
                high=Decimal(str(row[2])),
                low=Decimal(str(row[3])),
                close=Decimal(str(row[4])),
                volume=float(row[5] or 0),
                is_closed=is_closed,
            )
            if not include_forming and candle.is_forming_at(now):
                continue
            candles.append(candle)

        if len(candles) > count:
            candles = candles[-count:]
        if not candles:
            raise DataUnavailableError(
                f"no OHLCV in requested window for {symbol} via ccxt"
            )
        return candles

    # --------------------------------------------------------------- ticker
    def get_ticker(self, symbol: str) -> Ticker:
        raw = self._call("fetch_ticker", symbol)
        timestamp = ms_to_utc(raw.get("timestamp")) or now_utc()
        return Ticker(
            symbol=symbol,
            venue=Venue.CCXT,
            bid=_dec(raw.get("bid")),
            ask=_dec(raw.get("ask")),
            last=_dec(raw.get("last")) or _dec(raw.get("close")),
            timestamp=timestamp,
        )

    # ------------------------------------------------------------ instrument
    def get_symbol_spec(self, symbol: str) -> SymbolSpec:
        markets = self.load_markets()
        market = markets.get(symbol)
        if market is None:
            raise VenueRequestError(f"{self._exchange_id}: unknown symbol {symbol!r}")

        precision = market.get("precision") or {}
        limits = market.get("limits") or {}
        amount_limit = limits.get("amount") or {}
        fee = market.get("fees") or {}
        taker = fee.get("taker")
        base = str(market.get("base") or symbol.split("/")[0])
        quote = str(
            market.get("quote")
            or (symbol.split(":")[0].split("/")[1] if "/" in symbol else "")
        )

        contract_size = _dec(market.get("contractSize")) or Decimal(1)
        tick_size = _precision_to_tick(precision.get("price")) or Decimal("0.01")
        is_futures = bool(
            market.get("swap") or market.get("future") or market.get("option")
        )
        leverage_max = (limits.get("leverage") or {}).get("max")

        funding_interval_hours: int | None = None
        raw_hours = market.get("fundingIntervalHours")
        raw_interval = market.get("fundingInterval")
        try:
            if raw_hours is not None:
                funding_interval_hours = int(raw_hours)
            elif raw_interval is not None:
                interval_num = int(raw_interval)
                # ccxt exchanges report fundingInterval in ms, minutes or hours.
                if interval_num >= 3_600_000:
                    funding_interval_hours = interval_num // 3_600_000
                elif interval_num >= 60:
                    funding_interval_hours = interval_num // 60
                else:
                    funding_interval_hours = interval_num
        except (TypeError, ValueError):
            funding_interval_hours = None

        return SymbolSpec(
            symbol=symbol,
            venue=Venue.CCXT,
            base_asset=base,
            quote_asset=quote,
            contract_size=contract_size,
            tick_size=tick_size,
            # Monetary value of one price tick for one contract, in quote
            # currency (quote is the settlement currency for these markets).
            tick_value=tick_size * contract_size,
            currency=quote,
            min_volume=_dec(amount_limit.get("min")),
            max_volume=_dec(amount_limit.get("max")),
            volume_step=_precision_to_tick(precision.get("amount")),
            leverage=_dec(leverage_max),
            commission_per_lot=_dec(taker),
            funding_interval_hours=funding_interval_hours,
            is_futures=is_futures,
            specs_verified_at=now_utc(),
        )
