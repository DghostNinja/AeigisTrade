"""CoinGecko top-coin snapshot and market-breadth read."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from typing import Iterable, Optional

import requests

from aeigis.contracts.timestamps import ensure_utc, now_utc

COINGECKO_URL = "https://api.coingecko.com/api/v3/coins/markets"
SOURCE = "coingecko"
USER_AGENT = "Aeigis/0.6 crypto-heatmap research"


class HeatmapFetchError(RuntimeError):
    """The CoinGecko source could not be fetched or parsed."""


@dataclass(frozen=True)
class CoinRow:
    coin_id: str
    symbol: str
    name: str
    market_cap_rank: Optional[int] = None
    current_price: Optional[float] = None
    market_cap: Optional[float] = None
    change_24h: Optional[float] = None

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.coin_id,
            "symbol": self.symbol,
            "name": self.name,
            "market_cap_rank": self.market_cap_rank,
            "current_price": self.current_price,
            "market_cap": self.market_cap,
            "change_24h": self.change_24h,
        }


@dataclass(frozen=True)
class Heatmap:
    vs_currency: str
    captured_at: datetime
    coins: tuple[CoinRow, ...]
    percent_up: Optional[float]
    median_change_24h: Optional[float]
    total_market_cap: Optional[float]
    breadth_read: str
    top_n: int
    up_count: int = 0
    down_count: int = 0

    def as_dict(self) -> dict[str, object]:
        return {
            "vs_currency": self.vs_currency,
            "captured_at": self.captured_at.isoformat(),
            "coins": [coin.as_dict() for coin in self.coins],
            "percent_up": self.percent_up,
            "median_change_24h": self.median_change_24h,
            "total_market_cap": self.total_market_cap,
            "breadth_read": self.breadth_read,
            "top_n": self.top_n,
            "up_count": self.up_count,
            "down_count": self.down_count,
        }


def _number(value: object) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_markets(payload: object, *, top_n: Optional[int] = None) -> list[CoinRow]:
    if not isinstance(payload, list):
        raise HeatmapFetchError("CoinGecko payload is not a JSON list")
    rows: list[CoinRow] = []
    seen: set[str] = set()
    for item in payload:
        if not isinstance(item, dict):
            continue
        coin_id = str(item.get("id") or "").strip()
        symbol = str(item.get("symbol") or "").strip().upper()
        name = str(item.get("name") or "").strip()
        if not coin_id or not symbol or not name or coin_id in seen:
            continue
        seen.add(coin_id)
        rank = _number(item.get("market_cap_rank"))
        rows.append(
            CoinRow(
                coin_id=coin_id,
                symbol=symbol,
                name=name,
                market_cap_rank=int(rank) if rank is not None else None,
                current_price=_number(item.get("current_price")),
                market_cap=_number(item.get("market_cap")),
                change_24h=_number(item.get("price_change_percentage_24h")),
            )
        )
    rows.sort(
        key=lambda coin: (
            coin.market_cap_rank is None,
            coin.market_cap_rank or 0,
            -1.0 if coin.market_cap is None else -coin.market_cap,
        )
    )
    if top_n is not None:
        rows = rows[: max(0, int(top_n))]
    return rows


def compute_breadth(coins: Iterable[CoinRow]) -> tuple[
    Optional[float], Optional[float], Optional[float], str, int, int
]:
    items = list(coins)
    changes = [coin.change_24h for coin in items if coin.change_24h is not None]
    caps = [coin.market_cap for coin in items if coin.market_cap is not None]
    if not items:
        return (
            None,
            None,
            None,
            "No crypto data available, so no breadth read is made.",
            0,
            0,
        )
    up_count = sum(1 for change in changes if change > 0)
    down_count = sum(1 for change in changes if change < 0)
    percent_up = up_count / len(items) * 100.0 if items else None
    median_change = float(median(changes)) if changes else None
    total_cap = float(sum(caps)) if caps else None
    if percent_up is None:
        read = "No 24h change data is available for this snapshot."
    elif percent_up >= 65.0:
        read = (
            f"Risk-on: {up_count} of {len(items)} top coins are up over 24 "
            "hours, so participation is broad."
        )
    elif percent_up <= 35.0:
        read = (
            f"Risk-off: only {up_count} of {len(items)} top coins are up over "
            "24 hours, so most of the top of the market is lower."
        )
    else:
        read = (
            f"Mixed: {up_count} of {len(items)} top coins are up over 24 "
            "hours, so breadth is not one-sided."
        )
    return percent_up, median_change, total_cap, read, up_count, down_count


def build_heatmap(
    coins: Iterable[CoinRow],
    *,
    vs_currency: str = "usd",
    captured_at: datetime,
    top_n: Optional[int] = None,
) -> Heatmap:
    items = tuple(coins)
    percent_up, median_change, total_cap, read, up_count, down_count = (
        compute_breadth(items)
    )
    return Heatmap(
        vs_currency=str(vs_currency).strip().lower(),
        captured_at=ensure_utc(captured_at),
        coins=items,
        percent_up=percent_up,
        median_change_24h=median_change,
        total_market_cap=total_cap,
        breadth_read=read,
        top_n=top_n if top_n is not None else len(items),
        up_count=up_count,
        down_count=down_count,
    )


def fetch_markets(
    *,
    vs_currency: str = "usd",
    top_n: int = 25,
    timeout: float = 15.0,
    session: Optional[requests.Session] = None,
) -> list[dict]:
    client = session or requests
    params = {
        "vs_currency": str(vs_currency).strip().lower(),
        "order": "market_cap_desc",
        "per_page": max(1, min(250, int(top_n))),
        "page": 1,
        "price_change_percentage": "24h",
    }
    response = client.get(
        COINGECKO_URL,
        params=params,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise HeatmapFetchError("CoinGecko did not return JSON") from exc
    if not isinstance(payload, list):
        raise HeatmapFetchError("CoinGecko did not return a JSON list")
    return payload


def fetch_heatmap(
    *,
    vs_currency: str = "usd",
    top_n: int = 25,
    timeout: float = 15.0,
    captured_at: Optional[datetime] = None,
    session: Optional[requests.Session] = None,
) -> Heatmap:
    payload = fetch_markets(
        vs_currency=vs_currency,
        top_n=top_n,
        timeout=timeout,
        session=session,
    )
    coins = parse_markets(payload, top_n=top_n)
    if not coins:
        raise HeatmapFetchError("CoinGecko returned no usable coin rows")
    return build_heatmap(
        coins,
        vs_currency=vs_currency,
        captured_at=captured_at or now_utc(),
        top_n=top_n,
    )
