"""Bridge environment-backed context settings into a frozen risk config."""
from __future__ import annotations

from typing import Optional

from aeigis.config.settings import Settings, load_settings
from aeigis.risk.config import RiskConfig


def risk_config_from_settings(
    settings: Optional[Settings] = None,
    *,
    base: Optional[RiskConfig] = None,
) -> RiskConfig:
    """Return a ``RiskConfig`` with the news gate taken from the environment."""
    cfg = settings or load_settings()
    values = base.model_dump(mode="python") if base is not None else {}
    values.update(
        news_filter_enabled=cfg.news_filter_enabled,
        news_window_minutes=cfg.news_window_minutes,
        news_min_impact=cfg.news_min_impact,
    )
    return RiskConfig(**values)
