"""Curated plain-English explanations for economic-calendar events.

Every explanation is a fixed, hand-written note. It never invents a number: the
only numbers shown come from the feed's forecast and previous fields. Events not
covered by the curated list get a neutral one-liner instead of a guessed
playbook.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional

from aeigis.risk.news import NewsEvent

MAJOR_CURRENCIES = frozenset({"USD", "EUR", "GBP", "JPY"})


@dataclass(frozen=True)
class EventExplanation:
    what_it_measures: str
    why_it_moves_currency: str
    how_to_read: str
    typical_reaction: str
    major_kind: Optional[str]
    is_major: bool

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "FOMC",
        (
            "fomc statement",
            "fomc economic projections",
            "fomc press conference",
            "fomc meeting minutes",
            "fomc minutes",
            "federal open market",
            "federal funds rate",
        ),
    ),
    ("CORE_CPI", ("core cpi",)),
    ("CPI", ("cpi", "consumer price index")),
    ("CORE_PCE", ("core pce",)),
    ("PCE", ("pce", "personal consumption expenditures")),
    (
        "NFP",
        (
            "non-farm employment change",
            "nonfarm employment change",
            "non-farm payroll",
            "nonfarm payroll",
            "nonfarm employment",
        ),
    ),
    ("GDP", ("gdp", "gross domestic product")),
    ("RETAIL_SALES", ("retail sales",)),
    (
        "UNEMPLOYMENT",
        (
            "unemployment rate",
            "unemployment claims",
            "jobless claims",
            "claimant count",
        ),
    ),
    (
        "RATE_DECISION",
        (
            "interest rate decision",
            "rate decision",
            "rate statement",
            "monetary policy statement",
            "policy rate",
            "bank rate",
            "overnight rate",
            "main refinancing rate",
            "official cash rate",
            "cash rate",
        ),
    ),
)


_CURATED: dict[str, tuple[str, str, str, str]] = {
    "NFP": (
        "Non-Farm Payrolls counts the monthly change in jobs added by US "
        "businesses outside farming.",
        "Jobs and wage pressure feed Federal Reserve rate expectations, and "
        "rate expectations drive the dollar.",
        "A hot reading means more jobs than the forecast. A cool reading means "
        "fewer jobs than the forecast.",
        "A hotter than forecast print often supports USD and a cooler print "
        "often weakens it, though the unemployment rate and revisions can "
        "reverse the first move.",
    ),
    "FOMC": (
        "The FOMC sets the US federal funds target range and publishes its "
        "policy statement and projections.",
        "US policy rates anchor global dollar funding, Treasury yields and "
        "risk appetite.",
        "A hike, or a hold with hawkish guidance, is the hot side. A cut, or "
        "a hold with dovish guidance, is the cool side.",
        "Hawkish policy usually supports USD and dovish policy usually weakens "
        "it. The statement and projections can matter more than the rate "
        "itself.",
    ),
    "CPI": (
        "Consumer Price Index measures the change in prices paid by consumers "
        "for a basket of goods and services.",
        "Inflation is a main input to central-bank rate decisions, so it moves "
        "rate expectations and the currency.",
        "A hot reading means prices rose faster than forecast. A cool reading "
        "means prices rose slower than forecast.",
        "Hotter inflation usually supports the currency through higher rate "
        "expectations, and cooler inflation usually weakens it. Core detail "
        "can change the headline signal.",
    ),
    "CORE_CPI": (
        "Core CPI excludes food and energy to show the underlying inflation "
        "trend.",
        "Core inflation is watched closely because it is less volatile and "
        "feeds rate expectations.",
        "A hot reading means underlying prices rose faster than forecast. A "
        "cool reading means they rose slower than forecast.",
        "A hotter core print usually supports the currency and a cooler core "
        "print usually weakens it, especially when the headline agrees.",
    ),
    "GDP": (
        "Gross Domestic Product measures the change in the value of goods and "
        "services produced by an economy.",
        "Growth affects rate expectations and risk appetite, which both feed "
        "the currency.",
        "A hot reading means stronger growth than forecast. A cool reading "
        "means weaker growth than forecast.",
        "Stronger growth often supports the currency, but a very hot print can "
        "pressure risk assets if it raises rate expectations sharply.",
    ),
    "PCE": (
        "PCE Price Index measures consumer price changes using the personal "
        "consumption expenditures basket, a measure the Federal Reserve "
        "watches closely.",
        "The Fed treats PCE inflation as a key guide for policy, so it moves "
        "rate expectations.",
        "A hot reading means prices rose faster than forecast. A cool reading "
        "means prices rose slower than forecast.",
        "A hotter print usually supports the currency through rate "
        "expectations and a cooler print usually weakens it.",
    ),
    "CORE_PCE": (
        "Core PCE excludes food and energy and is a primary inflation gauge "
        "for the Federal Reserve.",
        "Core PCE influences policy expectations more than the volatile "
        "headline series.",
        "A hot reading means underlying prices rose faster than forecast. A "
        "cool reading means they rose slower than forecast.",
        "A hotter core print usually supports the currency and a cooler core "
        "print usually weakens it.",
    ),
    "RETAIL_SALES": (
        "Retail Sales measures the change in the value of retail purchases.",
        "Consumer demand is a large part of growth and informs rate "
        "expectations.",
        "A hot reading means stronger spending than forecast. A cool reading "
        "means weaker spending than forecast.",
        "Hotter sales often support the currency through growth and rate "
        "expectations, and cooler sales often weaken it.",
    ),
    "UNEMPLOYMENT": (
        "The unemployment rate is the share of the labor force that is jobless "
        "and actively looking for work.",
        "Labor-market slack feeds wage pressure and central-bank rate "
        "expectations.",
        "A hot labor market means a lower unemployment rate than forecast, or "
        "fewer jobless claims than forecast. A cool labor market is the "
        "reverse.",
        "A lower unemployment rate or fewer claims usually supports the "
        "currency, while a higher rate or more claims usually weakens it. Read "
        "it with the payrolls detail.",
    ),
    "RATE_DECISION": (
        "A central-bank rate decision sets or holds the policy interest rate "
        "for that currency.",
        "Policy rates set the return on holding the currency and shape rate "
        "expectations.",
        "A hike, or a hold with hawkish guidance, is the hot side. A cut, or a "
        "hold with dovish guidance, is the cool side.",
        "Hawkish policy usually supports the currency and dovish policy "
        "usually weakens it. The statement and vote split can move price more "
        "than the rate itself.",
    ),
}


def classify_major(title: str, currency: str) -> Optional[str]:
    """Return the curated major kind for a USD/EUR/GBP/JPY event, else None."""
    code = str(currency or "").strip().upper()
    if code not in MAJOR_CURRENCIES:
        return None
    text = str(title or "").strip().lower()
    if not text:
        return None
    for kind, patterns in _PATTERNS:
        if any(pattern in text for pattern in patterns):
            return kind
    return None


def is_major(title: str, currency: str) -> bool:
    return classify_major(title, currency) is not None


def _feed_note(event: NewsEvent) -> str:
    forecast = event.forecast or "not published"
    previous = event.previous or "not published"
    return f"Feed forecast: {forecast}. Feed previous: {previous}."


def explain_event(event: NewsEvent) -> EventExplanation:
    kind = classify_major(event.title, event.currency)
    if kind is None:
        return EventExplanation(
            what_it_measures=(
                f"Scheduled economic release from the feed: {event.title}."
            ),
            why_it_moves_currency=(
                "Its effect depends on the data and the rate backdrop; no "
                "curated interpretation is assigned to this title."
            ),
            how_to_read=(
                f"{_feed_note(event)} Compare the actual release with those "
                "values when it prints."
            ),
            typical_reaction=(
                "Reaction cannot be predicted from the title alone; treat it "
                "as event risk around the release time."
            ),
            major_kind=None,
            is_major=False,
        )
    what, why, how, reaction = _CURATED[kind]
    return EventExplanation(
        what_it_measures=what,
        why_it_moves_currency=why,
        how_to_read=f"{_feed_note(event)} {how}",
        typical_reaction=reaction,
        major_kind=kind,
        is_major=True,
    )
