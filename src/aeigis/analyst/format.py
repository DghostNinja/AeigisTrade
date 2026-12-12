"""Mobile-friendly HTML formatting for Telegram plan alerts.

The output uses only HTML tags supported by Telegram (``<b>``, ``<code>``,
``<pre>``, ``<a>``), keeps lines short, and never contains an em dash or en
dash. Dynamic text is HTML-escaped before insertion.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from html import escape
from typing import Iterable

from aeigis.analyst.plan import TradePlan
from aeigis.contracts.timestamps import ensure_utc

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

# Telegram rejects messages longer than 4096 characters, so keep a safe margin
# and fall back to a compact layout if a plan ever gets unusually wordy.
MAX_MESSAGE_LENGTH = 3800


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


def _when(value: datetime) -> str:
    return ensure_utc(value).strftime("%Y-%m-%d %H:%M UTC")


def _compact(plan: TradePlan) -> str:
    """Short fallback used only if the rich layout exceeds the safe limit."""
    timeframe = plan.setup_timeframe.value
    return "\n".join(
        [
            f"<b>{_escaped(plan.display_name)} {_escaped(plan.side_label)}</b>",
            (
                f"Entry <code>{_escaped(_price(plan.entry))}</code> | "
                f"Stop <code>{_escaped(_price(plan.stop_loss))}</code> | "
                f"Target <code>{_escaped(_price(plan.take_profit))}</code>"
            ),
            (
                f"Size <code>{_escaped(_size(plan.size))}</code> | "
                f"Risk {_escaped(_money(plan.risk_amount))} "
                f"({_escaped(_pct(plan.risk_pct))}) | "
                f"R:R <code>1:{_escaped(_ratio(plan.rr))}</code>"
            ),
            f'<a href="{_escaped(plan.chart_url)}">Open live chart '
            f"({timeframe})</a>",
            "Research/paper alert only. This is not an execution confirmation.",
        ]
    )


def format_plan_message(plan: TradePlan) -> str:
    """Render one plan as a compact Telegram HTML message."""
    checklist: Iterable[str] = CHECKLIST
    timeframe = plan.setup_timeframe.value
    setup_type = plan.setup_type or f"{timeframe} order block retest"
    lines = [
        f"<b>{_escaped(plan.display_name)} {_escaped(plan.side_label)}</b>",
        f"<b>Entry</b> <code>{_escaped(_price(plan.entry))}</code>",
        "",
        "<b>Levels</b>",
        (
            "<pre>"
            f"Entry    {_escaped(_price(plan.entry))}\n"
            f"Stop     {_escaped(_price(plan.stop_loss))}\n"
            f"Target   {_escaped(_price(plan.take_profit))}\n"
            f"Size     {_escaped(_size(plan.size))}\n"
            f"Risk     {_escaped(_money(plan.risk_amount))} "
            f"({_escaped(_pct(plan.risk_pct))} of "
            f"{_escaped(_money(plan.account_balance))})"
            "</pre>"
        ),
        f"<b>R:R</b> <code>1:{_escaped(_ratio(plan.rr))}</code>",
        "",
        "<b>Context</b>",
        (
            f"<b>Bias</b> {_escaped(plan.h4_bias.value)} | "
            f"<b>Trend</b> {_escaped(plan.trend or 'n/a')}"
        ),
        (
            f"<b>Session</b> {_escaped(plan.session or 'n/a')} | "
            f"<b>Setup</b> {_escaped(setup_type)}"
        ),
    ]
    if plan.valid_until is not None:
        lines.append(f"<b>Valid until</b> {_escaped(_when(plan.valid_until))}")
    if plan.why:
        lines.extend(["", "<b>Why</b>", _escaped(plan.why)])
    lines.extend(
        [
            "",
            "<b>Invalidation</b>",
            _escaped(plan.invalidation),
            "",
            "<b>News</b>",
            _escaped(plan.news_note),
            "",
            "<b>Pre-trade checklist</b>",
        ]
    )
    lines.extend(
        f"{index}. {_escaped(item)}"
        for index, item in enumerate(checklist, start=1)
    )
    lines.extend(
        [
            "",
            f'<a href="{_escaped(plan.chart_url)}">Open live chart '
            f"({timeframe})</a>",
            "Research/paper alert only. This is not an execution confirmation.",
        ]
    )
    message = _clean("\n".join(lines))
    if len(message) > MAX_MESSAGE_LENGTH:
        message = _clean(_compact(plan))
    return message


# Friendly alias for callers that prefer explicit names.
format_message = format_plan_message
