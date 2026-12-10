"""Deriv short-symbol <-> internal unified-symbol mapping (D4).

The new Deriv API identifies underlyings with short codes such as
``frxEURUSD`` (forex), ``cryBTCUSD`` (crypto) and ``R_100`` (synthetic).
Most of the system uses ``BASE/QUOTE`` symbols (``EUR/USD``, ``BTC/USD``);
for synthetic indices the Deriv code is kept verbatim because there is no
natural base/quote split.
"""
from __future__ import annotations

_CRYPTO_BASES = frozenset(
    {
        "BTC",
        "ETH",
        "BCH",
        "LTC",
        "XRP",
        "DOT",
        "ADA",
        "SOL",
        "DOGE",
        "BNB",
    }
)

_PREFIXES = ("frx", "cry")


def to_deriv_symbol(symbol: str) -> str:
    """Map an internal symbol to a Deriv short code.

    Already-short codes (no ``/`` and no ``:``) pass through unchanged. A
    ``BASE/QUOTE`` symbol becomes ``frxBASEQUOTE`` for forex/metals or
    ``cryBASEQUOTE`` for the crypto bases Deriv currently offers.
    """
    text = symbol.strip()
    if not text:
        raise ValueError("symbol must not be empty")
    if "/" not in text and ":" not in text:
        return text
    base, _, quote = text.partition("/")
    if not quote:
        base, _, quote = text.partition(":")
    base = base.strip().upper()
    quote = quote.split(":")[0].strip().upper()
    if not base or not quote:
        raise ValueError(f"cannot parse symbol {symbol!r}")
    prefix = "cry" if base in _CRYPTO_BASES else "frx"
    return f"{prefix}{base}{quote}"


def from_deriv_symbol(code: str, *, quote: str | None = None) -> str:
    """Map a Deriv short code back to an internal unified symbol."""
    text = code.strip()
    if not text:
        return text
    for prefix in _PREFIXES:
        if text.startswith(prefix) and len(text) > len(prefix) + 3:
            body = text[len(prefix) :]
            # Forex/metal/crypto codes are six-letter base+quote pairs.
            if len(body) == 6 and body.isalpha():
                return f"{body[:3]}/{body[3:]}"
            if len(body) == 7 and body.endswith("USD") and body[:4] == "XAU":
                return f"{body[:4]}/{body[4:]}"
    if quote and "/" not in text:
        return f"{text}/{quote}"
    return text


def base_quote(symbol: str, *, default_quote: str = "USD") -> tuple[str, str]:
    """Return (base, quote) for a symbol, tolerating Deriv short codes."""
    unified = from_deriv_symbol(symbol)
    if "/" in unified:
        base, _, quote = unified.partition("/")
        return base, quote
    return unified, default_quote
