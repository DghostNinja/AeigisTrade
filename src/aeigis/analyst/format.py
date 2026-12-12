"""Mobile-friendly HTML formatting for Telegram plan alerts.

The output uses only HTML tags supported by Telegram (``<b>``, ``<code>``,
``<a>``), keeps lines short, and never contains an em dash or en dash. Dynamic
text is HTML-escaped before insertion.
"""
from __future__ import annotations

from decimal import Decimal
from html import escape
from typing import Iterable

from aeigis.analyst.plan import TradePlan

# En dash, em dash, figure dash, horizontal bar, minus sign.
DASH_CHARS = (
    "\u2012",
    "\u2013",
    "\u2014",
    "\u2015",
    "\u2212",
)

CHECKLIST = (
    "Price is still at or near the entry",
    "Stop and target match your platform",
    "Risk fits your daily loss limit",
    "No high impact news window is active",
)


def _clean(text: object) -> str:
    value = str(text)
    for dash in DASH_CHARS:
        value = value.replace(dash, "-")
    return value


def _escaped(text: object) -> str:
    return escape(_clean(text), quote=True)


def _price(value: Decimal) -> str:
    text = format(Decimal(value), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _size(value: Decimal) -> str:
    return _price(value)


def _money(value: Decimal) -> str:
    return f"{Decimal(value):,.2f}"


def _pct(value: Decimal) -> str:
    return f"{Decimal(value):.1f}%"


def _ratio(value: Decimal) -> str:
    return _price(value)


def format_plan_message(plan: TradePlan) -> str:
    """Render one plan as a compact Telegram HTML message."""
    checklist: Iterable[str] = CHECKLIST
    lines = [
        f"<b>{_escaped(plan.display_name)} {plan.direction_label}</b>",
        f"<b>Setup:</b> {plan.setup_timeframe.value} BOS and order block retest",
        f"<b>H4 bias:</b> {plan.h4_bias.value}",
        f"<b>Entry:</b> <code>{_price(plan.entry)}</code>",
        f"<b>Stop:</b> <code>{_price(plan.stop_loss)}</code>",
        f"<b>Target:</b> <code>{_price(plan.take_profit)}</code>",
        f"<b>Size:</b> <code>{_size(plan.size)}</code>",
        (
            f"<b>Risk:</b> {_money(plan.risk_amount)} "
            f"({_pct(plan.risk_pct)} of {_money(plan.account_balance)})"
        ),
        f"<b>R:R:</b> 1:{_ratio(plan.rr)}",
        f"<b>Invalidation:</b> {_escaped(plan.invalidation)}",
        f"<b>News:</b> {_escaped(plan.news_note)}",
        "",
        "<b>Pre-trade checklist</b>",
    ]
    lines.extend(f"- {_escaped(item)}" for item in checklist)
    lines.extend(
        [
            "",
            f'<a href="{_escaped(plan.chart_url)}">Open live chart '
            f"({plan.setup_timeframe.value})</a>",
            "Research/paper alert only. This is not an execution confirmation.",
        ]
    )
    message = "\n".join(lines)
    # Defensive: dynamic calendar text could still carry a dash character.
    return _clean(message)


# Friendly alias for callers that prefer explicit names.
format_message = format_plan_message
