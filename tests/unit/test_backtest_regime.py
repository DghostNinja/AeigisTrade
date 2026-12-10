from __future__ import annotations

from datetime import datetime, timezone

from aeigis.backtest import RegimeTag, SessionTag, tag_regime, tag_session
from aeigis.smc.enums import Trend

UTC = timezone.utc


def _at(hour: int) -> datetime:
    return datetime(2026, 6, 1, hour, 0, tzinfo=UTC)


def test_session_tags_cover_the_utc_day() -> None:
    assert tag_session(_at(1)) is SessionTag.ASIA
    assert tag_session(_at(9)) is SessionTag.LONDON
    assert tag_session(_at(14)) is SessionTag.NEW_YORK
    assert tag_session(_at(22)) is SessionTag.OFF_HOURS


def test_regime_tags_map_from_h4_trend() -> None:
    assert tag_regime(Trend.BULLISH) is RegimeTag.TREND_UP
    assert tag_regime(Trend.BEARISH) is RegimeTag.TREND_DOWN
    assert tag_regime(Trend.RANGING) is RegimeTag.RANGING
