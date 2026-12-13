"""Optional entry-quality filters layered on the tradeable preset."""
from __future__ import annotations

from decimal import Decimal

from aeigis.backtest import MarketDataset, SymbolData, run_backtest
from aeigis.backtest.config import BacktestConfig, ExecutionConfig, StopMode
from aeigis.contracts.enums import Timeframe
from aeigis.risk.config import RiskConfig
from aeigis.smc import analyze, closed_candles, entry_spd
from aeigis.smc.config import SMCPresets
from aeigis.smc.enums import Direction
from tests.unit.backtest_fixtures import WIN_ROWS, m5_with, signal_dataset
from tests.unit.risk_fixtures import make_spec
from tests.unit.smc_fixtures import (
    AS_OF,
    H4_BULLISH,
    H4_START,
    M15_BOS,
    M15_START,
    M5_START,
    SYMBOL,
    VENUE,
    bullish_h4,
    m15_bos,
    m5_confirm,
    make_series,
)

# A BOS with an order block but no qualifying inducement: the only swing high
# (1.1030) sits below the order block high (1.1040), so the IFC fallback does
# not qualify as an IDM.
NO_IDM_M15 = [
    ("1.0950", "1.1000", "1.0940", "1.0980"),
    ("1.0980", "1.1030", "1.0970", "1.1000"),
    ("1.1000", "1.1020", "1.0990", "1.1010"),
    ("1.1040", "1.1040", "1.1000", "1.1010"),
    ("1.1010", "1.1200", "1.1005", "1.1180"),
]


def _config(smc) -> BacktestConfig:
    return BacktestConfig(
        smc=smc,
        risk=RiskConfig.simple(),
        execution=ExecutionConfig(
            reward_multiple=Decimal("2.0"),
            stop_mode=StopMode.STRUCTURE,
            breakeven_at_r=Decimal("1.0"),
        ),
    )


def _dataset(m15_rows, m5) -> MarketDataset:
    h4 = make_series(Timeframe.H4, H4_BULLISH, H4_START, symbol=SYMBOL)
    m15 = make_series(Timeframe.M15, m15_rows, M15_START, symbol=SYMBOL)
    item = SymbolData(
        symbol=SYMBOL,
        venue=VENUE,
        spec=make_spec(symbol=SYMBOL),
        h4=tuple(h4),
        m15=tuple(m15),
        m5=tuple(m5),
    )
    return MarketDataset((item,), dataset_ref="quality-entry")


def _no_idm_dataset() -> MarketDataset:
    return _dataset(NO_IDM_M15, m5_with(SYMBOL, WIN_ROWS))


def _premium_m5():
    """Reach the order block but keep the M5 close in premium.

    The early low drags the dealing-range equilibrium below the entry close,
    so a bullish SPD entry must be rejected even though the touch and
    reaction are otherwise valid.
    """
    lead = make_series(
        Timeframe.M5,
        [("1.0600", "1.0650", "1.0500", "1.0550")],
        M5_START - Timeframe.M5.duration,
        symbol=SYMBOL,
    )
    return tuple(lead) + m5_with(SYMBOL, WIN_ROWS)


def _premium_m5_dataset() -> MarketDataset:
    return _dataset(M15_BOS, _premium_m5())


def test_tradeable_quality_flags_and_shared_exits() -> None:
    quality = SMCPresets.tradeable_quality()
    assert quality.require_spd is True
    assert quality.require_fvg_in_ob is True
    assert quality.require_idm is False
    assert quality.require_premium_discount_entry is False
    assert quality.min_displacement_boost == 0.0
    assert SMCPresets.tradeable_quality(require_idm=True).require_idm is True

    tradeable = BacktestConfig.tradeable()
    filtered = BacktestConfig.tradeable_quality()
    assert filtered.execution == tradeable.execution
    assert filtered.risk == tradeable.risk
    assert filtered.config_hash != tradeable.config_hash


def test_tradeable_quality_is_deterministic() -> None:
    smc = SMCPresets.tradeable_quality(require_fvg_in_ob=False)
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    first = run_backtest(dataset, _config(smc))
    second = run_backtest(dataset, _config(smc))
    assert len(first.trades) == 1
    assert first.trades == second.trades
    assert first.equity_curve == second.equity_curve
    assert first.config_hash == second.config_hash


def test_each_quality_filter_reduces_trade_count() -> None:
    baseline = run_backtest(_no_idm_dataset(), _config(SMCPresets.tradeable()))
    assert len(baseline.trades) == 1

    cases = {
        "fvg": SMCPresets.tradeable_quality(
            require_spd=False, require_fvg_in_ob=True
        ),
        "idm": SMCPresets.tradeable_quality(
            require_spd=False, require_fvg_in_ob=False, require_idm=True
        ),
        "displacement": SMCPresets.tradeable_quality(
            require_spd=False,
            require_fvg_in_ob=False,
            min_displacement_boost=3.0,
        ),
    }
    for label, smc in cases.items():
        filtered = run_backtest(_no_idm_dataset(), _config(smc))
        assert filtered.trades == (), label

    spd_baseline = run_backtest(
        _premium_m5_dataset(), _config(SMCPresets.tradeable())
    )
    assert len(spd_baseline.trades) == 1
    spd_filtered = run_backtest(
        _premium_m5_dataset(),
        _config(SMCPresets.tradeable_quality(require_fvg_in_ob=False)),
    )
    assert spd_filtered.trades == ()


def test_spd_rejects_wrong_side_entry() -> None:
    premium = closed_candles(_premium_m5(), AS_OF)
    quality = SMCPresets.tradeable_quality()
    long_ok, long_info = entry_spd(premium, Direction.BULLISH, quality)
    short_ok, short_info = entry_spd(premium, Direction.BEARISH, quality)
    assert long_ok is False
    assert long_info is not None and long_info.zone.value == "PREMIUM"
    assert short_ok is True
    assert short_info is not None and short_info.zone.value == "PREMIUM"

    bundle = analyze(
        SYMBOL,
        bullish_h4(),
        m15_bos(),
        _premium_m5(),
        SMCPresets.tradeable_quality(require_fvg_in_ob=False),
        as_of=AS_OF,
        spread_ok=True,
    )
    assert bundle.setup is not None and bundle.setup.valid
    assert bundle.confirmation is not None
    assert bundle.confirmation.spd_ok is False
    assert bundle.confirmation.entry_confirmed is False
    assert any(
        "SPD filter" in reason for reason in bundle.confirmation.reasons
    )
