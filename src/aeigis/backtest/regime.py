"""Deterministic session and market-regime tagging for reporting."""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from aeigis.contracts.timestamps import ensure_utc
from aeigis.smc.enums import Trend


class SessionTag(str, Enum):
    ASIA = "ASIA"
    LONDON = "LONDON"
    NEW_YORK = "NEW_YORK"
    OFF_HOURS = "OFF_HOURS"


class RegimeTag(str, Enum):
    TREND_UP = "TREND_UP"
    TREND_DOWN = "TREND_DOWN"
    RANGING = "RANGING"


def tag_session(moment: datetime) -> SessionTag:
    """Coarse UTC session tag.

    Windows are intentionally simple and documented rather than pretending to
    model exact broker session boundaries:

    * ASIA:      00:00–07:59
    * LONDON:    08:00–12:59
    * NEW_YORK:  13:00–20:59
    * OFF_HOURS: 21:00–23:59
    """
    hour = ensure_utc(moment).hour
    if 0 <= hour < 8:
        return SessionTag.ASIA
    if 8 <= hour < 13:
        return SessionTag.LONDON
    if 13 <= hour < 21:
        return SessionTag.NEW_YORK
    return SessionTag.OFF_HOURS


def tag_regime(trend: Trend) -> RegimeTag:
    if trend is Trend.BULLISH:
        return RegimeTag.TREND_UP
    if trend is Trend.BEARISH:
        return RegimeTag.TREND_DOWN
    return RegimeTag.RANGING
