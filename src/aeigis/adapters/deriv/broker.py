"""Deriv execution adapter implementing ExecutionPort / BrokerPort (D4).

Deriv's new API trades *options contracts*, not spot lots:

* LONG/SHORT map to ``CALL``/``PUT`` for forex and ``MULTUP``/``MULTDOWN``
  for crypto (the only contract family Deriv currently offers for crypto).
* The order ``volume`` is the contract **stake** in account currency.
* A successful ``buy`` opens a contract; that is the fill. ``cancel`` first
  asks Deriv to cancel the deal (only some contracts support this) and, if
  that is rejected, sells the contract back at market to flatten it.

Safety: by default the broker only resolves *demo* accounts. Submitting or
cancelling on a non-demo account requires both ``demo=False`` and
``allow_live=True``. Drills never set those. Credentials and OTP URLs are
never logged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from aeigis.adapters.deriv.adapter import (
    DerivAdapter,
    epoch_to_utc,
    side_from_contract,
)
from aeigis.adapters.deriv.symbols import from_deriv_symbol, to_deriv_symbol
from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)
from aeigis.contracts.account import Position
from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.timestamps import now_utc
from aeigis.execution.errors import (
    BrokerError,
    BrokerNetworkError,
    UnknownOrderError,
)
from aeigis.execution.models import (
    BrokerSnapshot,
    Fill,
    OrderRequest,
    OrderState,
    OrderStatusSnapshot,
)

_TERMINAL = frozenset(
    {OrderState.FILLED, OrderState.REJECTED, OrderState.CANCELED}
)
_UNKNOWN_CODES = frozenset(
    {
        "ContractNotFound",
        "ContractNotFoundError",
        "InvalidContractId",
        "ContractIdNotFound",
    }
)
_UNKNOWN_MARKERS = (
    "contract not found",
    "contractnotfound",
    "not found",
)


def _float_dec(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    return Decimal(str(value))


@dataclass
class _ContractRecord:
    request: OrderRequest
    contract_id: int
    state: OrderState
    filled_volume: Decimal
    avg_fill_price: Optional[Decimal]
    updated_at: datetime
    raw_status: str
    entry_spot: Optional[Decimal] = None
    fills: list[Fill] = field(default_factory=list)

    def snapshot(self) -> OrderStatusSnapshot:
        remaining = (
            Decimal("0")
            if self.state in _TERMINAL
            else self.request.volume - self.filled_volume
        )
        return OrderStatusSnapshot(
            client_order_id=self.request.client_order_id,
            broker_order_id=str(self.contract_id),
            state=self.state,
            filled_volume=self.filled_volume,
            avg_fill_price=self.avg_fill_price,
            remaining_volume=remaining,
            updated_at=self.updated_at,
            raw_status=self.raw_status,
        )


class DerivBroker(DerivAdapter):
    """ExecutionPort + BrokerPort over the OTP-authenticated Deriv WS."""

    def __init__(
        self,
        api_token: str,
        app_id: str,
        *,
        account_id: Optional[str] = None,
        demo: bool = True,
        allow_live: bool = False,
        rest_url: str = "https://api.derivws.com",
        public_ws_url: str = (
            "wss://api.derivws.com/trading/v1/options/ws/public"
        ),
        timeout: float = 15.0,
        max_retries: int = 3,
        rest_client: Any = None,
        transport: Any = None,
        multiplier: int = 100,
        forex_duration: int = 15,
        forex_duration_unit: str = "m",
        contract_type_override: Optional[str] = None,
    ) -> None:
        super().__init__(
            api_token,
            app_id,
            account_id=account_id,
            demo=demo,
            rest_url=rest_url,
            public_ws_url=public_ws_url,
            timeout=timeout,
            max_retries=max_retries,
            rest_client=rest_client,
            transport=transport,
        )
        self._allow_live = bool(allow_live)
        self._multiplier = int(multiplier)
        self._forex_duration = int(forex_duration)
        self._forex_duration_unit = forex_duration_unit
        self._contract_type_override = contract_type_override
        self._contracts: dict[str, _ContractRecord] = {}
        self._by_contract_id: dict[str, _ContractRecord] = {}

    # -------------------------------------------------------------- guards
    def _assert_can_trade(self) -> dict[str, Any]:
        account = self.resolve_account()
        account_type = str(account.get("account_type") or "")
        if account_type != "demo":
            if not (self._allow_live and not self._demo):
                raise BrokerError(
                    "refusing to trade on a non-demo Deriv account "
                    "(demo=True or allow_live=True with demo=False required)"
                )
        return account

    def _currency(self, account: dict[str, Any]) -> str:
        return str(account.get("currency") or "USD")

    def _contract_type(self, request: OrderRequest, code: str) -> str:
        if self._contract_type_override:
            return self._contract_type_override
        if code.startswith("cry"):
            return "MULTUP" if request.side is Side.LONG else "MULTDOWN"
        return "CALL" if request.side is Side.LONG else "PUT"

    # ------------------------------------------------------------ transport
    def _call(self, payload: dict[str, Any], *, key: str) -> dict[str, Any]:
        try:
            return self._authenticated(payload, key=key)
        except DataUnavailableError as exc:
            raise BrokerNetworkError(
                f"Deriv network failure during {key} ({type(exc).__name__})"
            ) from None
        except AdapterAuthError as exc:
            raise BrokerError(f"Deriv authentication rejected during {key}") from exc
        except VenueRequestError as exc:
            raise BrokerError(f"Deriv rejected {key}: {exc}") from exc

    @staticmethod
    def _is_unknown(exc: Exception) -> bool:
        code = getattr(exc, "code", None)
        if code in _UNKNOWN_CODES:
            return True
        text = str(exc).lower()
        return any(marker in text for marker in _UNKNOWN_MARKERS)

    def _proposal_payload(
        self, request: OrderRequest, *, code: str, currency: str
    ) -> tuple[dict[str, Any], str]:
        contract_type = self._contract_type(request, code)
        payload: dict[str, Any] = {
            "proposal": 1,
            "amount": float(request.volume),
            "basis": "stake",
            "contract_type": contract_type,
            "currency": currency,
            "underlying_symbol": code,
        }
        if contract_type in {"MULTUP", "MULTDOWN", "ACCU"} or code.startswith(
            "cry"
        ):
            payload["multiplier"] = self._multiplier
        else:
            payload["duration"] = self._forex_duration
            payload["duration_unit"] = self._forex_duration_unit
        return payload, contract_type

    # -------------------------------------------------------------- execution
    def submit(self, request: OrderRequest) -> OrderStatusSnapshot:
        existing = self._contracts.get(request.client_order_id)
        if existing is not None:
            return existing.snapshot()

        if request.stop_loss is not None or request.take_profit is not None:
            raise BrokerError(
                "Deriv options use contract-level exits; price SL/TP are not "
                "mapped by this adapter, so the order is refused rather than "
                "submitted unprotected"
            )

        account = self._assert_can_trade()
        code = to_deriv_symbol(request.symbol)
        currency = self._currency(account)
        proposal_payload, contract_type = self._proposal_payload(
            request, code=code, currency=currency
        )

        def _buy_request(results: list[dict[str, Any]]):
            proposal = (results[0].get("proposal") or {}) if results else {}
            proposal_id = proposal.get("id")
            ask_price = _float_dec(proposal.get("ask_price"))
            if not proposal_id or ask_price is None:
                raise BrokerError("Deriv proposal response was incomplete")
            return (
                {
                    "buy": str(proposal_id),
                    "price": float(ask_price),
                    "passthrough": {"client_order_id": request.client_order_id},
                },
                "buy",
            )

        # Proposal ids are scoped to a single WebSocket session, so the
        # proposal and its buy must share one authenticated connection.
        try:
            responses = self._authenticated_sequence(
                [(proposal_payload, "proposal"), _buy_request]
            )
        except BrokerError:
            raise
        except DataUnavailableError as exc:
            # The buy may or may not have reached Deriv.
            raise BrokerNetworkError(
                f"Deriv network failure during proposal/buy "
                f"({type(exc).__name__})"
            ) from None
        except AdapterAuthError as exc:
            raise BrokerError("Deriv authentication rejected during proposal/buy") from exc
        except VenueRequestError as exc:
            raise BrokerError(f"Deriv rejected proposal/buy: {exc}") from exc

        proposal_response = responses[0]
        buy_response = responses[1]
        proposal = proposal_response.get("proposal") or {}
        ask_price = _float_dec(proposal.get("ask_price"))
        receipt = buy_response.get("buy") or {}
        contract_id = receipt.get("contract_id")
        if contract_id is None:
            raise BrokerError("Deriv buy response did not include a contract id")
        buy_price = _float_dec(receipt.get("buy_price")) or ask_price
        occurred_at = (
            epoch_to_utc(receipt.get("purchase_time"))
            if receipt.get("purchase_time")
            else now_utc()
        )
        fill = Fill(
            fill_id=f"{request.client_order_id}:1",
            client_order_id=request.client_order_id,
            occurred_at=occurred_at,
            price=buy_price,
            volume=request.volume,
            commission=Decimal("0"),
        )
        record = _ContractRecord(
            request=request,
            contract_id=int(contract_id),
            state=OrderState.SUBMITTED,
            filled_volume=request.volume,
            avg_fill_price=buy_price,
            updated_at=occurred_at,
            raw_status=f"open:{contract_type}",
            entry_spot=_float_dec(proposal.get("spot")),
            fills=[fill],
        )
        self._contracts[request.client_order_id] = record
        self._by_contract_id[str(record.contract_id)] = record
        return record.snapshot()

    def status(self, client_order_id: str) -> OrderStatusSnapshot:
        record = self._contracts.get(client_order_id)
        if record is None:
            raise UnknownOrderError(client_order_id)
        if record.state in _TERMINAL:
            return record.snapshot()
        try:
            response = self._authenticated(
                {"proposal_open_contract": 1, "contract_id": record.contract_id},
                key="proposal_open_contract",
            )
        except DataUnavailableError as exc:
            raise BrokerNetworkError(
                f"Deriv network failure during status ({type(exc).__name__})"
            ) from None
        except (VenueRequestError, AdapterAuthError) as exc:
            if self._is_unknown(exc):
                raise UnknownOrderError(client_order_id) from exc
            raise BrokerError(f"Deriv rejected status: {exc}") from exc

        block = response.get("proposal_open_contract") or {}
        raw_status = str(block.get("status") or "open").lower()
        is_sold = bool(block.get("is_sold"))
        is_expired = bool(block.get("is_expired"))
        if raw_status in {"sold", "cancelled"} or is_sold:
            record.state = OrderState.CANCELED
        elif raw_status in {"won", "lost"} or (is_expired and raw_status not in {"open"}):
            record.state = OrderState.FILLED
        else:
            record.state = OrderState.SUBMITTED
        record.raw_status = raw_status
        record.updated_at = (
            epoch_to_utc(block.get("current_spot_time"))
            if block.get("current_spot_time")
            else now_utc()
        )
        return record.snapshot()

    def cancel(
        self, client_order_id: str, *, occurred_at: datetime
    ) -> OrderStatusSnapshot:
        record = self._contracts.get(client_order_id)
        if record is None:
            raise UnknownOrderError(client_order_id)
        if record.state in _TERMINAL:
            return record.snapshot()

        cancel_error: Optional[Exception] = None
        try:
            self._authenticated(
                {"cancel": record.contract_id}, key="cancel"
            )
            record.state = OrderState.CANCELED
            record.raw_status = "cancelled"
            record.updated_at = occurred_at
            return record.snapshot()
        except DataUnavailableError as exc:
            raise BrokerNetworkError(
                f"Deriv network failure during cancel ({type(exc).__name__})"
            ) from None
        except (VenueRequestError, AdapterAuthError) as exc:
            cancel_error = exc

        # Most Deriv contracts are not cancellable, so flatten via sell at
        # market. This is the normal close path for demo execution drills.
        try:
            self._authenticated(
                {"sell": record.contract_id, "price": 0}, key="sell"
            )
            record.state = OrderState.CANCELED
            record.raw_status = "sold"
            record.updated_at = occurred_at
            return record.snapshot()
        except DataUnavailableError as exc:
            raise BrokerNetworkError(
                f"Deriv network failure during sell-to-close "
                f"({type(exc).__name__})"
            ) from None
        except (VenueRequestError, AdapterAuthError) as exc:
            raise BrokerError(
                "Deriv could neither cancel nor sell the contract: "
                f"cancel={cancel_error}; sell={exc}"
            ) from exc

    def fills(self, client_order_id: str) -> list[Fill]:
        record = self._contracts.get(client_order_id)
        if record is None:
            raise UnknownOrderError(client_order_id)
        return list(record.fills)

    # ----------------------------------------------------------------- state
    def _open_contracts(self) -> list[dict[str, Any]]:
        return self._portfolio_contracts()

    def snapshot(self) -> BrokerSnapshot:
        self.resolve_account()
        contracts = self._open_contracts()
        positions = [self._position_from_contract(c) for c in contracts]
        seen: set[str] = set()
        open_orders: list[OrderStatusSnapshot] = []
        for contract in contracts:
            contract_id = str(contract.get("contract_id"))
            seen.add(contract_id)
            record = self._by_contract_id.get(contract_id)
            if record is not None:
                record.state = OrderState.SUBMITTED
                record.raw_status = "open"
                open_orders.append(record.snapshot())
            else:
                open_orders.append(
                    OrderStatusSnapshot(
                        client_order_id=f"deriv-{contract_id}",
                        broker_order_id=contract_id,
                        state=OrderState.SUBMITTED,
                        filled_volume=_float_dec(contract.get("buy_price"))
                        or Decimal("0"),
                        avg_fill_price=_float_dec(contract.get("buy_price")),
                        remaining_volume=Decimal("0"),
                        updated_at=now_utc(),
                        raw_status="open",
                    )
                )
        for record in self._contracts.values():
            if record.state in _TERMINAL or str(record.contract_id) in seen:
                continue
            open_orders.append(record.snapshot())
        return BrokerSnapshot(
            occurred_at=now_utc(),
            source="deriv-demo" if self.is_demo else "deriv",
            positions=tuple(positions),
            open_orders=tuple(open_orders),
        )
