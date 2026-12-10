"""OANDA v20 REST adapter (forex/metals/CFDs) — D1: free practice account.

Read-only in Phase 2: candles, pricing, instrument specs, account/positions/
orders. Credentials come from env only and are never logged (spec §8).
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

import requests

from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)
from aeigis.adapters.retry import with_retries
from aeigis.contracts.account import AccountSnapshot, Order, Position
from aeigis.contracts.enums import OrderStatus, OrderType, Side, Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec, Ticker
from aeigis.contracts.timestamps import ensure_utc, now_utc, parse_iso_utc

_DEFAULT_URL = "https://api-fxpractice.oanda.com"

_ORDER_TYPE_MAP = {
    "MARKET": OrderType.MARKET,
    "LIMIT": OrderType.LIMIT,
    "STOP": OrderType.STOP,
    "MARKET_IF_TOUCHED": OrderType.STOP,
}
_ORDER_STATE_MAP = {
    "PENDING": OrderStatus.PENDING,
    "TRIGGERED": OrderStatus.ACCEPTED,
    "FILLED": OrderStatus.FILLED,
    "CANCELLED": OrderStatus.CANCELLED,
    "REJECTED": OrderStatus.REJECTED,
}


def _dec(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise VenueRequestError(f"non-decimal numeric from venue: {value!r}") from exc


def to_oanda_instrument(symbol: str) -> str:
    """Internal unified symbol -> OANDA instrument ('EUR/USD' -> 'EUR_USD')."""
    return symbol.replace("/", "_")


def from_oanda_instrument(instrument: str) -> str:
    """OANDA instrument -> internal unified symbol ('EUR_USD' -> 'EUR/USD')."""
    return instrument.replace("_", "/")


class OandaAdapter:
    """MarketDataAdapter + AccountDataAdapter over the OANDA v20 REST API."""

    venue = Venue.OANDA

    def __init__(
        self,
        api_token: str,
        account_id: str,
        *,
        api_url: str = _DEFAULT_URL,
        timeout: float = 15.0,
        max_retries: int = 3,
        session: Optional[requests.Session] = None,
    ) -> None:
        if not api_token:
            raise AdapterAuthError("OANDA_API_TOKEN is not configured")
        if not account_id:
            raise AdapterAuthError("OANDA_ACCOUNT_ID is not configured")
        self._account_id = account_id
        self._base_url = api_url.rstrip("/")
        self._timeout = timeout
        self._max_retries = max_retries
        self._session = session or requests.Session()
        # Token lives only in the session auth header; never logged, never
        # included in exception messages, never exposed via repr/str (spec §8).
        self._session.headers.update(
            {
                "Authorization": f"Bearer {api_token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )

    # ------------------------------------------------------------------ http
    def _get(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        def call() -> Any:
            url = f"{self._base_url}{path}"
            try:
                resp = self._session.get(url, params=params, timeout=self._timeout)
            except (requests.ConnectionError, requests.Timeout):
                raise  # with_retries handles transport failures
            if resp.status_code in (401, 403):
                # Message deliberately excludes token and headers.
                raise AdapterAuthError(
                    f"OANDA rejected credentials (HTTP {resp.status_code}) on {path}"
                )
            if resp.status_code >= 400:
                detail = ""
                try:
                    detail = str(resp.json().get("errorMessage", ""))[:200]
                except Exception:
                    detail = resp.text[:200]
                raise VenueRequestError(
                    f"OANDA HTTP {resp.status_code} on {path}: {detail}",
                    status_code=resp.status_code,
                )
            return resp.json()

        return with_retries(
            call,
            max_retries=self._max_retries,
            what=f"OANDA {path}",
        )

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
        if count is None and start is None and end is None:
            count = 100
        params: dict[str, Any] = {"granularity": timeframe.value, "price": "M"}
        if count is not None:
            params["count"] = count
        if start is not None:
            params["from"] = ensure_utc(start).isoformat().replace("+00:00", "Z")
        if end is not None:
            params["to"] = ensure_utc(end).isoformat().replace("+00:00", "Z")

        instrument = to_oanda_instrument(symbol)
        payload = self._get(f"/v3/instruments/{instrument}/candles", params)
        raw_candles = payload.get("candles")
        if not raw_candles:
            raise DataUnavailableError(f"no candles in OANDA response for {symbol}")

        now = now_utc()
        candles: list[Candle] = []
        for item in raw_candles:
            prices = item.get("mid") or item.get("bid") or item.get("ask")
            if not prices:
                continue  # volume-only bar without OHLC: unusable, skip not fabricate
            candle = Candle(
                symbol=symbol,
                venue=Venue.OANDA,
                timeframe=timeframe,
                open_time=parse_iso_utc(item["time"]),
                open=Decimal(str(prices["o"])),
                high=Decimal(str(prices["h"])),
                low=Decimal(str(prices["l"])),
                close=Decimal(str(prices["c"])),
                volume=float(item.get("volume", 0)),
                # OANDA marks the live forming candle complete=false.
                is_closed=bool(item.get("complete", False)),
            )
            if not include_forming and candle.is_forming_at(now):
                continue
            candles.append(candle)

        candles.sort(key=lambda c: c.open_time)
        if not candles:
            raise DataUnavailableError(f"no usable candles for {symbol} from OANDA")
        return candles

    # --------------------------------------------------------------- ticker
    def get_ticker(self, symbol: str) -> Ticker:
        instrument = to_oanda_instrument(symbol)
        payload = self._get(
            f"/v3/accounts/{self._account_id}/pricing",
            {"instruments": instrument},
        )
        prices = payload.get("prices") or []
        for entry in prices:
            if entry.get("instrument") != instrument:
                continue
            bids = entry.get("bids") or []
            asks = entry.get("asks") or []
            bid = _dec(bids[0]["price"]) if bids else None
            ask = _dec(asks[0]["price"]) if asks else None
            ts = parse_iso_utc(entry.get("time") or payload.get("time"))
            last = None
            if bid is not None and ask is not None:
                last = (bid + ask) / 2  # OANDA pricing has no trade last; midpoint
            return Ticker(
                symbol=symbol,
                venue=Venue.OANDA,
                bid=bid,
                ask=ask,
                last=last,
                timestamp=ts,
            )
        raise DataUnavailableError(f"no pricing entry for {symbol} from OANDA")

    # ------------------------------------------------------------ instrument
    def get_symbol_spec(self, symbol: str) -> SymbolSpec:
        instrument = to_oanda_instrument(symbol)
        payload = self._get(f"/v3/instruments/{instrument}")
        info = payload.get("instrument") or payload
        pip_location = info.get("pipLocation")
        tick_size = (
            Decimal(10) ** int(pip_location) if pip_location is not None else Decimal("0.00001")
        )
        parts = symbol.split("/")
        base, quote = (parts[0], parts[1]) if len(parts) == 2 else (symbol, symbol)
        margin_rate = _dec(info.get("marginRate"))
        leverage = (Decimal(1) / margin_rate) if margin_rate and margin_rate > 0 else None
        min_volume = _dec(info.get("minimumTradeSize"))
        max_volume = _dec(info.get("maximumOrderUnits"))
        # `tradeUnitsPrecision` is the number of decimal places allowed for
        # units, so the smallest step is 10**-precision (0 -> whole units).
        units_precision = info.get("tradeUnitsPrecision")
        volume_step = (
            Decimal(1).scaleb(-int(units_precision))
            if units_precision is not None
            else Decimal(1)
        )
        return SymbolSpec(
            symbol=symbol,
            venue=Venue.OANDA,
            base_asset=base,
            quote_asset=quote,
            contract_size=Decimal(1),  # OANDA trades in whole units of the instrument
            tick_size=tick_size,
            tick_value=tick_size,  # value of one tick per 1 unit, in quote currency
            currency=quote,
            min_volume=min_volume,
            max_volume=max_volume,
            volume_step=volume_step,
            leverage=leverage,
            is_futures=False,
            specs_verified_at=now_utc(),
        )

    # --------------------------------------------------------------- account
    def get_account(self) -> AccountSnapshot:
        payload = self._get(f"/v3/accounts/{self._account_id}/summary")
        acct = payload.get("account") or {}
        return AccountSnapshot(
            account_id=str(acct.get("id", self._account_id)),
            currency=str(acct.get("currency", "")),
            equity=_dec(acct.get("NAV")) or Decimal(0),
            balance=_dec(acct.get("balance")) or Decimal(0),
            margin_used=_dec(acct.get("marginUsed")) or Decimal(0),
            free_margin=_dec(acct.get("marginAvailable")) or Decimal(0),
            leverage=_dec(acct.get("leverage")) or Decimal(1),
            open_positions=self.get_positions(),
            open_orders=self.get_orders(),
            timestamp=now_utc(),
        )

    def get_positions(self) -> list[Position]:
        payload = self._get(f"/v3/accounts/{self._account_id}/openTrades")
        positions: list[Position] = []
        for trade in payload.get("trades") or []:
            units = _dec(trade.get("currentUnits")) or Decimal(0)
            if units == 0:
                continue
            sl = trade.get("stopLossOrder") or {}
            tp = trade.get("takeProfitOrder") or {}
            extensions = trade.get("clientExtensions") or {}
            positions.append(
                Position(
                    position_id=str(trade["id"]),
                    symbol=from_oanda_instrument(trade["instrument"]),
                    venue=Venue.OANDA,
                    side=Side.LONG if units > 0 else Side.SHORT,
                    volume=abs(units),
                    entry_price=_dec(trade.get("price")) or Decimal(0),
                    current_sl=_dec(sl.get("price")),
                    current_tp=_dec(tp.get("price")),
                    open_time=parse_iso_utc(trade["openTime"]),
                    swap_accrued=_dec(trade.get("financing")),
                    unrealized_pnl=_dec(trade.get("unrealizedPL")),
                    magic=extensions.get("tag"),
                    comment=extensions.get("comment"),
                )
            )
        return positions

    def get_orders(self) -> list[Order]:
        payload = self._get(f"/v3/accounts/{self._account_id}/openOrders")
        orders: list[Order] = []
        for entry in payload.get("orders") or []:
            units = _dec(entry.get("units")) or Decimal(0)
            created = parse_iso_utc(entry["createTime"])
            raw_type = str(entry.get("type", "MARKET"))
            orders.append(
                Order(
                    order_id=str(entry["id"]),
                    client_order_id=str(entry.get("id")),
                    symbol=from_oanda_instrument(entry["instrument"]),
                    venue=Venue.OANDA,
                    side=Side.LONG if units >= 0 else Side.SHORT,
                    type=_ORDER_TYPE_MAP.get(raw_type, OrderType.MARKET),
                    requested_volume=abs(units),
                    filled_volume=Decimal(0),
                    status=_ORDER_STATE_MAP.get(
                        str(entry.get("state", "PENDING")), OrderStatus.PENDING
                    ),
                    submitted_at=created,
                    updated_at=created,
                    broker_status_raw=str(entry.get("state", "")),
                )
            )
        return orders
