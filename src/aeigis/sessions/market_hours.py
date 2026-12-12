"""UTC market-hours classification shared by the evidence and analyst gates.

The rules are intentionally simple and documented rather than pretending to
model every broker holiday or early close:

* Crypto (codes beginning ``cry`` or unified bases such as ``BTC/USD``) trades
  24/7, so it is always open.
* Forex (codes beginning ``frx``) trades from Sunday 22:00 UTC until Friday
  22:00 UTC. Friday 22:00 UTC through Sunday 22:00 UTC is the weekend close.
* Metals and indices (``XAU``, ``XAG``, ``US30``, ``NAS100`` and similar) use
  the forex-like week by default because their venue hours normally follow the
  forex week.
* Unknown symbols also use the forex-like week. This is the conservative
  default: an unknown instrument is treated as closed on the weekend instead
  of risking an alert or paper trade on stale weekend data.

The boundaries live in :class:`MarketHoursConfig`, so callers may override
them for another venue or instrument without changing this module.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from aeigis.contracts.timestamps import ensure_utc

CRYPTO_BASES = frozenset(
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

METAL_BASES = frozenset({"XAU", "XAG", "XPT", "XPD"})

INDEX_BASES = frozenset(
    {
        "US30",
        "US500",
        "NAS100",
        "SPX500",
        "GER30",
        "UK100",
        "JP225",
        "AUS200",
        "HK50",
        "EU50",
        "FRA40",
    }
)


@dataclass(frozen=True)
class MarketHoursConfig:
    """Configurable weekly close for non-crypto instruments.

    Weekdays use Python semantics: Monday is 0 and Sunday is 6. The close is
    inclusive of ``weekend_close_hour:00``, so a Friday 22:00 UTC timestamp is
    closed while Friday 21:59 UTC is open. The weekly open is inclusive of
    ``week_open_hour:00`` on ``week_open_weekday``.
    """

    crypto_prefixes: tuple[str, ...] = ("cry",)
    crypto_bases: frozenset[str] = CRYPTO_BASES
    forex_prefixes: tuple[str, ...] = ("frx",)
    metal_bases: frozenset[str] = METAL_BASES
    index_bases: frozenset[str] = INDEX_BASES
    weekend_close_weekday: int = 4
    weekend_close_hour: int = 22
    week_open_weekday: int = 6
    week_open_hour: int = 22

    def __post_init__(self) -> None:
        if not 0 <= self.weekend_close_weekday <= 6:
            raise ValueError("weekend_close_weekday must be in 0..6")
        if not 0 <= self.week_open_weekday <= 6:
            raise ValueError("week_open_weekday must be in 0..6")
        if self.weekend_close_weekday == self.week_open_weekday:
            raise ValueError("weekend close and open weekdays must differ")
        if not 0 <= self.weekend_close_hour <= 23:
            raise ValueError("weekend_close_hour must be in 0..23")
        if not 0 <= self.week_open_hour <= 23:
            raise ValueError("week_open_hour must be in 0..23")


DEFAULT_MARKET_HOURS = MarketHoursConfig()


def _matches_prefix(text: str, prefixes: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(lowered.startswith(prefix.lower()) for prefix in prefixes)


def instrument_class(
    symbol: str, *, config: MarketHoursConfig = DEFAULT_MARKET_HOURS
) -> str:
    """Return ``crypto``, ``forex``, ``metal/index`` or ``unknown``."""
    text = str(symbol).strip().upper()
    if not text:
        return "unknown"

    if _matches_prefix(text, config.crypto_prefixes):
        return "crypto"

    if _matches_prefix(text, config.forex_prefixes):
        prefix_length = next(
            len(prefix)
            for prefix in config.forex_prefixes
            if text.lower().startswith(prefix.lower())
        )
        body = text[prefix_length:]
        if body in config.crypto_bases:
            return "crypto"
        if any(body.startswith(name) for name in config.metal_bases):
            return "metal/index"
        if any(body.startswith(name) for name in config.index_bases):
            return "metal/index"
        return "forex"

    base = text.split("/")[0].split(":")[0]
    if base in config.crypto_bases:
        return "crypto"
    if base in config.metal_bases or base in config.index_bases:
        return "metal/index"
    return "unknown"


def _weekend_closed(now: datetime, config: MarketHoursConfig) -> bool:
    weekday = now.weekday()
    minute = now.hour * 60 + now.minute

    if weekday == config.weekend_close_weekday:
        return minute >= config.weekend_close_hour * 60
    if weekday == config.week_open_weekday:
        return minute < config.week_open_hour * 60

    day = (config.weekend_close_weekday + 1) % 7
    while day != config.week_open_weekday:
        if weekday == day:
            return True
        day = (day + 1) % 7
    return False


def market_status(
    symbol: str,
    now_utc: datetime,
    *,
    config: MarketHoursConfig = DEFAULT_MARKET_HOURS,
) -> tuple[bool, str]:
    """Return ``(is_open, reason)`` for ``symbol`` at ``now_utc``.

    Crypto is always open. Every other class is open from Sunday 22:00 UTC to
    Friday 22:00 UTC and closed for the weekend.
    """
    now = ensure_utc(now_utc)
    kind = instrument_class(symbol, config=config)

    if kind == "crypto":
        return True, "crypto market open 24/7"

    label = (
        "unknown symbol treated as forex-like"
        if kind == "unknown"
        else f"{kind} market"
    )
    if not _weekend_closed(now, config):
        return (
            True,
            f"{label} open (Sunday 22:00 UTC to Friday 22:00 UTC)",
        )
    return (
        False,
        f"{label} closed for weekend (Friday 22:00 UTC to Sunday 22:00 UTC)",
    )
