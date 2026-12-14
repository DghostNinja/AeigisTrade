"""Convert an Aeigis plan into an Exness-style lot size for a real account.

Aeigis sizes in its own volume units (Deriv contract units, ``tick_value`` =
``tick_size``). That number is NOT a broker lot, so placing it directly on an
Exness account would be wrong by orders of magnitude. This module does the last
mile: given entry, stop, equity and risk percent, it returns the lot size that
risks exactly that percentage, rounded DOWN to the broker step.

    python -m aeigis.lots --symbol GBP/USD --entry 1.30000 --sl 1.29800 \
        --equity 500 --risk-pct 1.5

If the broker minimum lot already risks more than the budget, it says so instead
of rounding up into an oversized trade.
"""
from __future__ import annotations

import argparse
import sys
from decimal import ROUND_DOWN, Decimal
from typing import Optional, Sequence

from aeigis.adapters.deriv import from_deriv_symbol, to_deriv_symbol
from aeigis.adapters.errors import DataUnavailableError, VenueRequestError
from aeigis.analyst.config import load_analyst_config
from aeigis.analyst.monitor import build_deriv_adapter

#: Contract size per 1.00 lot, in the quote currency of the pair.
CONTRACT_SIZES: dict[str, Decimal] = {
    "XAU": Decimal("100"),   # 100 troy ounces per lot
    "XAG": Decimal("5000"),  # 5,000 ounces per lot
    "BTC": Decimal("1"),
    "ETH": Decimal("10"),
}
DEFAULT_CONTRACT_SIZE = Decimal("100000")  # standard FX lot
LOT_STEP = Decimal("0.01")
MIN_LOT = Decimal("0.01")


def _parts(symbol: str) -> tuple[str, str]:
    text = str(symbol).strip()
    if "/" in text:
        base, quote = text.upper().split("/", 1)
        return base.strip(), quote.strip()
    code = text if text.lower().startswith(("frx", "cry")) else to_deriv_symbol(text)
    display = from_deriv_symbol(code)
    if "/" in display:
        base, quote = display.upper().split("/", 1)
        return base.strip(), quote.strip()
    raise ValueError(f"cannot split {symbol!r} into base/quote")


def _contract_size(base: str) -> Decimal:
    return CONTRACT_SIZES.get(base.upper(), DEFAULT_CONTRACT_SIZE)


def _quote_to_usd(quote: str, price: Decimal, adapter) -> Decimal:
    """How many USD one unit of the quote currency is worth right now.

    Tries ``<quote>/USD`` first, then the inverse ``USD/<quote>`` and inverts it,
    because Deriv lists USD/CAD rather than CAD/USD.
    """
    quote = quote.upper()
    if quote == "USD":
        return Decimal("1")
    if adapter is None:
        raise ValueError("no price adapter available for currency conversion")

    def _last(pair: str) -> Optional[Decimal]:
        try:
            ticker = adapter.get_ticker(to_deriv_symbol(pair))
        except (DataUnavailableError, VenueRequestError, KeyError):
            return None
        for attr in ("last", "bid", "ask"):
            raw = getattr(ticker, attr, None)
            if raw is not None and Decimal(str(raw)) > 0:
                return Decimal(str(raw))
        return None

    direct = _last(f"{quote}/USD")
    if direct is not None:
        return direct
    inverse = _last(f"USD/{quote}")
    if inverse is not None and inverse > 0:
        return Decimal("1") / inverse
    raise ValueError(
        f"cannot convert {quote} to USD (no live rate for {quote}/USD or its "
        "inverse); price the trade in USD-quoted terms instead"
    )


def lots_for_risk(
    symbol: str,
    entry: Decimal,
    stop: Decimal,
    equity: Decimal,
    risk_pct: Decimal,
    *,
    adapter=None,
) -> dict[str, object]:
    base, quote = _parts(symbol)
    distance = abs(Decimal(entry) - Decimal(stop))
    if distance <= 0:
        raise ValueError("stop must differ from entry")
    contract = _contract_size(base)
    rate = _quote_to_usd(quote, Decimal(entry), adapter) if adapter is not None else Decimal("1")
    risk_usd = Decimal(equity) * Decimal(risk_pct) / Decimal("100")
    risk_per_lot = distance * contract * rate
    raw_lots = risk_usd / risk_per_lot if risk_per_lot > 0 else Decimal("0")
    lots = (raw_lots / LOT_STEP).to_integral_value(rounding=ROUND_DOWN) * LOT_STEP
    min_lot_risk = risk_per_lot * MIN_LOT
    return {
        "symbol": f"{base}/{quote}",
        "entry": Decimal(entry),
        "stop": Decimal(stop),
        "distance": distance,
        "equity": Decimal(equity),
        "risk_pct": Decimal(risk_pct),
        "risk_usd": risk_usd,
        "contract": contract,
        "quote_to_usd": rate,
        "risk_per_lot_usd": risk_per_lot,
        "raw_lots": raw_lots,
        "lots": lots,
        "min_lot_risk_usd": min_lot_risk,
        "executable": lots >= MIN_LOT,
    }


def _fmt(value: object, places: int = 5) -> str:
    return f"{Decimal(value):,.{places}f}"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="aeigis-lots",
        description="Lot size for a given risk on a broker account (Exness-style contract sizes).",
    )
    parser.add_argument("--symbol", required=True, help="e.g. GBP/USD, frxGBPUSD, XAU/USD")
    parser.add_argument("--entry", required=True)
    parser.add_argument("--sl", required=True)
    parser.add_argument("--equity", required=True)
    parser.add_argument("--risk-pct", default="1.5")
    parser.add_argument(
        "--no-rate",
        action="store_true",
        help="Assume the quote currency is USD when converting (no network).",
    )
    args = parser.parse_args(argv)

    adapter = None
    if not args.no_rate:
        try:
            adapter = build_deriv_adapter(load_analyst_config())
        except Exception:  # noqa: BLE001 - conversion falls back to 1
            adapter = None

    try:
        result = lots_for_risk(
            args.symbol,
            Decimal(args.entry),
            Decimal(args.sl),
            Decimal(args.equity),
            Decimal(args.risk_pct),
            adapter=adapter,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"{result['symbol']}  entry {_fmt(result['entry'])}  stop {_fmt(result['stop'])}")
    print(f"stop distance      {_fmt(result['distance'])} price units")
    print(f"account            {_fmt(result['equity'], 2)} USD, risk {result['risk_pct']}% = {_fmt(result['risk_usd'], 2)} USD")
    print(f"contract size      {_fmt(result['contract'], 0)} per lot, quote->USD {_fmt(result['quote_to_usd'], 5)}")
    print(f"risk per 1.00 lot  {_fmt(result['risk_per_lot_usd'], 2)} USD")
    if result["executable"]:
        print(f"LOTS               {_fmt(result['lots'], 2)}  (raw {_fmt(result['raw_lots'], 4)})")
        print(f"actual risk        {_fmt(result['lots'] * Decimal(str(result['risk_per_lot_usd'])), 2)} USD")
    else:
        max_stop = result["risk_usd"] / (
            Decimal(str(result["contract"]))
            * Decimal(str(result["quote_to_usd"]))
            * MIN_LOT
        )
        print(f"LOTS               none at this size")
        print(
            f"                    the smallest lot ({MIN_LOT}) already risks "
            f"{_fmt(result['min_lot_risk_usd'], 2)} USD, above the "
            f"{_fmt(result['risk_usd'], 2)} USD budget"
        )
        print(
            f"                    at this account size this instrument only works "
            f"with a stop narrower than {_fmt(max_stop)} price units"
        )
        print("                    otherwise skip it or fund the account further")
    return 0


if __name__ == "__main__":
    sys.exit(main())
