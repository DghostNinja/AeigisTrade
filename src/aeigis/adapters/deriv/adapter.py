"""Deriv market-data + account adapter over the new API (D4).

Market data uses the public WebSocket endpoint
``wss://api.derivws.com/trading/v1/options/ws/public``:

* candles  -> ``ticks_history`` with ``style=candles`` + ``granularity``
* ticker   -> ``ticks`` (bid/ask/quote)
* symbols  -> ``active_symbols`` + ``contracts_for``

Account state uses a short-lived OTP from ``POST .../accounts/{id}/otp`` and
the authenticated demo/real WebSocket. No token or OTP is ever logged.

Deriv options candles expose OHLC but no volume, so normalized candles carry
``volume=0.0`` rather than a fabricated value. Closed-candle discipline is
enforced by the candle window, not by venue flags: a bar is closed only once
``open_time + timeframe <= now``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from aeigis.adapters.deriv.client import (
    DEFAULT_PUBLIC_WS_URL,
    DEFAULT_REST_URL,
    DerivRestClient,
    DerivWebSocketClient,
)
from aeigis.adapters.deriv.symbols import (
    base_quote,
    from_deriv_symbol,
    to_deriv_symbol,
)
from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)
from aeigis.contracts.account import AccountSnapshot, Order, Position
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec, Ticker
from aeigis.contracts.timestamps import now_utc

# Deriv accepts this full candle granularity ladder (verified against the
# public ticks_history endpoint). Values are seconds per bar.
DERIV_GRANULARITY: dict[Timeframe, int] = {
    Timeframe.M1: 60,
    Timeframe.M3: 180,
    Timeframe.M5: 300,
    Timeframe.M10: 600,
    Timeframe.M15: 900,
    Timeframe.M30: 1800,
    Timeframe.H1: 3600,
    Timeframe.H2: 7200,
    Timeframe.H4: 14400,
    Timeframe.H8: 28800,
    Timeframe.D1: 86400,
}
_TIMEFRAME_GRANULARITY = DERIV_GRANULARITY

_LONG_CONTRACTS = frozenset(
    {
        "CALL",
        "CALLE",
        "MULTUP",
        "ASIANU",
        "HIGHER",
        "RUNHIGH",
        "TICKHIGH",
        "RESETCALL",
        "TURBOSLONG",
        "VANILLALONGCALL",
    }
)


def _dec(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise VenueRequestError(
            f"non-decimal numeric from Deriv: {value!r}"
        ) from exc


def epoch_to_utc(epoch: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError) as exc:
        raise VenueRequestError(f"invalid Deriv epoch: {epoch!r}") from exc


def side_from_contract(contract_type: str) -> Side:
    text = str(contract_type).upper()
    return Side.LONG if text in _LONG_CONTRACTS else Side.SHORT


class DerivAdapter:
    """MarketDataAdapter + AccountDataAdapter for Deriv options (read-only)."""

    venue = Venue.DERIV

    def __init__(
        self,
        api_token: str,
        app_id: str,
        *,
        account_id: Optional[str] = None,
        demo: bool = True,
        rest_url: str = DEFAULT_REST_URL,
        public_ws_url: str = DEFAULT_PUBLIC_WS_URL,
        timeout: float = 15.0,
        max_retries: int = 3,
        rest_client: Optional[DerivRestClient] = None,
        transport: Optional[DerivWebSocketClient] = None,
    ) -> None:
        if not api_token:
            raise AdapterAuthError("DERIV_API_TOKEN is not configured")
        if not app_id:
            raise AdapterAuthError("DERIV_APP_ID is not configured")
        self._demo = bool(demo)
        self._account_id = account_id
        self._account: Optional[dict[str, Any]] = None
        self._accounts: Optional[list[dict[str, Any]]] = None
        self._rest = rest_client or DerivRestClient(
            api_token,
            app_id,
            base_url=rest_url,
            timeout=timeout,
            max_retries=max_retries,
        )
        self._ws = transport or DerivWebSocketClient(
            self._rest,
            public_url=public_ws_url,
            timeout=timeout,
            max_retries=max_retries,
        )

    # --------------------------------------------------------------- symbols
    def list_accounts(self) -> list[dict[str, Any]]:
        if self._accounts is None:
            self._accounts = list(self._rest.list_accounts())
        return list(self._accounts)

    def resolve_account(self, *, refresh: bool = False) -> dict[str, Any]:
        """Return the configured (or first suitable) account record.

        In demo mode only an ``account_type == "demo"`` account can ever be
        selected. This is the guard that keeps execution drills off real money.
        """
        if self._account is not None and not refresh:
            return self._account
        accounts = self.list_accounts()
        candidates = accounts
        if self._demo:
            candidates = [
                item for item in accounts if item.get("account_type") == "demo"
            ]
            if not candidates:
                raise AdapterAuthError(
                    "DERIV_DEMO is true but the token has no demo account"
                )
        if self._account_id:
            for item in candidates:
                if str(item.get("account_id")) == str(self._account_id):
                    self._account = item
                    return item
            raise AdapterAuthError(
                "configured Deriv account is missing or not permitted in demo mode"
            )
        if not candidates:
            raise AdapterAuthError("token has no usable Deriv options account")
        self._account = candidates[0]
        self._account_id = str(self._account.get("account_id"))
        return self._account

    @property
    def account_id(self) -> str:
        return str(self.resolve_account().get("account_id"))

    @property
    def is_demo(self) -> bool:
        return self.resolve_account().get("account_type") == "demo"

    # --------------------------------------------------------------- candles
    def _public_request(
        self, payload: dict[str, Any], *, key: str
    ) -> dict[str, Any]:
        return self._ws.request(payload, key=key, authenticated=False)

    def _active_symbols(self) -> list[dict[str, Any]]:
        payload = self._public_request(
            {"active_symbols": "brief"}, key="active_symbols"
        )
        return list(payload.get("active_symbols") or [])

    def _contracts_for(self, code: str) -> list[dict[str, Any]]:
        payload = self._public_request(
            {"contracts_for": code}, key="contracts_for"
        )
        block = payload.get("contracts_for") or {}
        return list(block.get("available") or [])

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
        granularity = _TIMEFRAME_GRANULARITY.get(timeframe)
        if granularity is None:
            raise VenueRequestError(
                f"Deriv does not support timeframe {timeframe.value}"
            )
        code = to_deriv_symbol(symbol)
        payload: dict[str, Any] = {
            "ticks_history": code,
            "end": int(end.timestamp()) if end is not None else "latest",
            "style": "candles",
            "granularity": granularity,
            "adjust_start_time": 1,
        }
        if count is not None:
            payload["count"] = max(1, min(int(count), 5000))
        if start is not None:
            payload["start"] = int(start.timestamp())
        response = self._public_request(payload, key="candles")
        raw = response.get("candles") or []
        if not raw:
            raise DataUnavailableError(
                f"no candles returned by Deriv for {symbol}"
            )

        now = now_utc()
        start_dt = start
        end_dt = end
        candles: list[Candle] = []
        for item in raw:
            open_time = epoch_to_utc(item.get("epoch"))
            if start_dt is not None and open_time < start_dt:
                continue
            if end_dt is not None and open_time >= end_dt:
                continue
            try:
                candle = Candle(
                    symbol=symbol,
                    venue=Venue.DERIV,
                    timeframe=timeframe,
                    open_time=open_time,
                    open=Decimal(str(item["open"])),
                    high=Decimal(str(item["high"])),
                    low=Decimal(str(item["low"])),
                    close=Decimal(str(item["close"])),
                    volume=0.0,  # Deriv candles carry no volume
                    is_closed=(open_time + timeframe.duration) <= now,
                )
            except (KeyError, ValueError) as exc:
                raise VenueRequestError(
                    f"invalid Deriv candle for {symbol}: {item!r}"
                ) from exc
            if not include_forming and candle.is_forming_at(now):
                continue
            candles.append(candle)

        candles.sort(key=lambda c: c.open_time)
        if not candles:
            raise DataUnavailableError(
                f"no usable candles in requested window for {symbol} from Deriv"
            )
        if count is not None and len(candles) > count:
            candles = candles[-count:]
        return candles

    # --------------------------------------------------------------- ticker
    def get_ticker(self, symbol: str) -> Ticker:
        code = to_deriv_symbol(symbol)
        response = self._public_request({"ticks": code}, key="tick")
        tick = response.get("tick") or {}
        bid = _dec(tick.get("bid"))
        ask = _dec(tick.get("ask"))
        quote = _dec(tick.get("quote"))
        if bid is not None and ask is not None and bid > ask:
            # A crossed quote is unusable; fall back to the last trade quote.
            bid = ask = quote
        last = quote
        if last is None and bid is not None and ask is not None:
            last = (bid + ask) / 2
        timestamp = epoch_to_utc(tick.get("epoch")) if tick.get("epoch") else now_utc()
        if bid is None and ask is None and last is None:
            raise DataUnavailableError(f"no tick data for {symbol} from Deriv")
        return Ticker(
            symbol=symbol,
            venue=Venue.DERIV,
            bid=bid,
            ask=ask,
            last=last,
            timestamp=timestamp,
        )

    # ------------------------------------------------------------ instrument
    def get_symbol_spec(self, symbol: str) -> SymbolSpec:
        code = to_deriv_symbol(symbol)
        info: Optional[dict[str, Any]] = None
        active_error: Optional[Exception] = None
        try:
            for item in self._active_symbols():
                if item.get("underlying_symbol") == code:
                    info = item
                    break
        except (DataUnavailableError, VenueRequestError) as exc:
            active_error = exc
        if info is None and active_error is not None:
            raise active_error
        if info is None:
            raise VenueRequestError(f"unknown Deriv symbol {symbol!r} ({code})")

        available: list[dict[str, Any]] = []
        try:
            available = self._contracts_for(code)
        except (DataUnavailableError, VenueRequestError):
            available = []  # metadata still usable; contract check is advisory
        if not available:
            # An empty contracts list means the symbol cannot currently be
            # traded; refuse instead of inventing specs.
            raise VenueRequestError(
                f"Deriv reports no tradable contracts for {symbol!r} ({code})"
            )

        base, quote = base_quote(code)
        pip_size = _dec(info.get("pip_size"))
        tick_size = pip_size if pip_size and pip_size > 0 else Decimal("0.00001")
        return SymbolSpec(
            symbol=symbol,
            venue=Venue.DERIV,
            base_asset=base,
            quote_asset=quote,
            contract_size=Decimal(1),
            tick_size=tick_size,
            tick_value=tick_size,
            currency=quote,
            min_volume=Decimal("1"),  # Deriv minimum stake is 1 account-currency unit
            max_volume=None,
            volume_step=Decimal("0.01"),
            leverage=None,
            spread_typical=None,
            commission_per_lot=None,
            is_futures=False,
            specs_verified_at=now_utc(),
        )

    # --------------------------------------------------------------- account
    def _authenticated(self, payload: dict[str, Any], *, key: str) -> dict[str, Any]:
        return self._ws.request(
            payload,
            key=key,
            authenticated=True,
            account_id=self.account_id,
            retry=False,
        )

    def _authenticated_sequence(self, requests: list[Any]) -> list[dict[str, Any]]:
        """Run a proposal/order sequence on one OTP-authenticated socket."""
        return self._ws.request_sequence(
            requests,
            authenticated=True,
            account_id=self.account_id,
            retry=False,
        )

    def _portfolio_contracts(self) -> list[dict[str, Any]]:
        payload = self._authenticated({"portfolio": 1}, key="portfolio")
        block = payload.get("portfolio") or {}
        return list(block.get("contracts") or [])

    def _position_from_contract(self, contract: dict[str, Any]) -> Position:
        contract_type = str(contract.get("contract_type") or "")
        entry = _dec(contract.get("entry_spot")) or _dec(contract.get("buy_price"))
        volume = _dec(contract.get("buy_price")) or _dec(contract.get("payout")) or Decimal(1)
        return Position(
            position_id=str(contract.get("contract_id")),
            symbol=from_deriv_symbol(str(contract.get("underlying_symbol") or "")),
            venue=Venue.DERIV,
            side=side_from_contract(contract_type),
            volume=volume,
            entry_price=entry if entry and entry > 0 else Decimal("0.00000001"),
            current_sl=None,
            current_tp=None,
            open_time=epoch_to_utc(
                contract.get("purchase_time")
                or contract.get("date_start")
            ),
            swap_accrued=None,
            unrealized_pnl=_dec(contract.get("profit")),
            magic=None,
            comment=contract_type or None,
        )

    def get_account(self) -> AccountSnapshot:
        account = self.resolve_account()
        balance_payload = self._authenticated({"balance": 1}, key="balance")
        balance_block = balance_payload.get("balance") or {}
        balance = _dec(balance_block.get("balance")) or Decimal(0)
        positions = self.get_positions()
        currency = str(
            balance_block.get("currency")
            or account.get("currency")
            or "USD"
        )
        return AccountSnapshot(
            account_id=str(account.get("account_id")),
            currency=currency,
            equity=balance,
            balance=balance,
            margin_used=Decimal(0),
            free_margin=balance,
            leverage=Decimal(1),
            open_positions=positions,
            open_orders=[],
            timestamp=now_utc(),
        )

    def get_positions(self) -> list[Position]:
        return [self._position_from_contract(c) for c in self._portfolio_contracts()]

    def get_orders(self) -> list[Order]:
        # Deriv options are contracts, not resting orders. Open contracts are
        # reported as positions; there is no pending-order book.
        return []
