from __future__ import annotations

import pytest

from aeigis.contracts.enums import Timeframe
from aeigis.smc import analyze
from tests.unit.smc_fixtures import (
    AS_OF,
    M15_START,
    SYMBOL,
    bullish_h4,
    cfg,
    make_series,
    m15_bos,
    m15_lifecycle,
    m5_confirm,
    mirror_rows,
    M15_BOS,
)


def test_aligned_full_bundle_is_clean_and_confirmed() -> None:
    config = cfg()
    bundle = analyze(
        SYMBOL, bullish_h4(), m15_bos(), m5_confirm(), config, as_of=AS_OF
    )
    assert bundle.symbol == SYMBOL
    assert bundle.config_hash == config.config_hash
    assert bundle.bias.bias.value == "BULLISH"
    assert bundle.setup is not None and bundle.setup.valid
    assert bundle.confirmation is not None
    assert bundle.confirmation.entry_confirmed is True
    assert bundle.conflicts == ()
    assert len(bundle.order_blocks) == 1
    assert bundle.liquidity.price == m15_bos()[-1].close


def test_flags_bias_vs_m15_structure_conflict() -> None:
    bearish_m15 = make_series(
        Timeframe.M15, mirror_rows(M15_BOS), M15_START
    )
    bundle = analyze(
        SYMBOL, bullish_h4(), bearish_m15, m5_confirm(), cfg(), as_of=AS_OF
    )
    assert bundle.bias.bias.value == "BULLISH"
    assert bundle.structure.trend.value == "BEARISH"
    assert bundle.setup is None
    assert any(
        conflict.kind.value == "BIAS_SETUP_STRUCTURE"
        for conflict in bundle.conflicts
    )


def test_flags_setup_invalidation_conflict() -> None:
    m15 = m15_lifecycle()
    as_of = m15[6].close_time
    bundle = analyze(
        SYMBOL, bullish_h4(), m15, m5_confirm(), cfg(), as_of=as_of
    )
    assert bundle.setup is not None and bundle.setup.valid is False
    assert bundle.confirmation is not None
    assert bundle.confirmation.setup_still_valid is False
    assert any(
        conflict.kind.value == "SETUP_CONFIRMATION"
        for conflict in bundle.conflicts
    )


def test_timeframe_and_symbol_inputs_are_validated() -> None:
    with pytest.raises(ValueError):
        analyze(
            SYMBOL, m15_bos(), m15_bos(), m5_confirm(), cfg(), as_of=AS_OF
        )
    with pytest.raises(ValueError):
        analyze(
            "GBP/USD", bullish_h4(), m15_bos(), m5_confirm(), cfg(), as_of=AS_OF
        )
