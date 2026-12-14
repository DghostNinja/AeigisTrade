"""Explain why the engine did or did not take a setup at one moment in time.

Usage (times are WAT by default, matching the playbook windows):

    python -m aeigis.explain --symbol frxGBPUSD --at "2026-12-12 09:30"

It fetches the H4/M15/M5 history that ends at that moment, runs the exact
production pipeline with the live preset, and prints every gate in order: entry
window, H4 bias, M15 structure, order block quality, setup validity, M5
confirmation. Nothing is re-simulated or approximated, so this answers "why did
Aeigis miss the setup I saw" with the same code that sends the alerts.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from aeigis.adapters.deriv import from_deriv_symbol, to_deriv_symbol
from aeigis.analyst.monitor import build_deriv_adapter
from aeigis.analyst.config import load_analyst_config
from aeigis.backtest.config import PRESET_NAMES, BacktestConfig
from aeigis.contracts.enums import Timeframe
from aeigis.smc.config import SMCPresets
from aeigis.smc.mtf import analyze
from aeigis.smc.tcr import within_trade_window

H4_BARS = 240
M15_BARS = 500
M5_BARS = 700


def _parse_moment(text: str, offset_minutes: int) -> datetime:
    """Parse a naive local time into UTC using the playbook offset."""
    raw = str(text).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            local = datetime.strptime(raw, fmt)
            break
        except ValueError:
            continue
    else:
        raise ValueError(
            f"cannot parse --at {text!r}; use 'YYYY-MM-DD HH:MM'"
        )
    return (local - timedelta(minutes=int(offset_minutes))).replace(
        tzinfo=timezone.utc
    )


def _symbol_code(value: str) -> str:
    text = str(value).strip()
    return to_deriv_symbol(text) if "/" in text else text


def _yes(flag: Optional[bool]) -> str:
    if flag is None:
        return "n/a"
    return "PASS" if flag else "FAIL"


def explain(symbol: str, moment: datetime, preset: str, adapter) -> int:
    config = BacktestConfig.for_preset(preset)
    smc = config.smc
    code = _symbol_code(symbol)
    display = from_deriv_symbol(code)

    print(f"symbol {display} ({code})  at {moment:%Y-%m-%d %H:%M} UTC  preset {preset}")
    print()

    allowed, reason = within_trade_window(moment, smc)
    windows = ", ".join(smc.trade_windows)
    print(f"1. entry window ({windows}, offset {smc.trade_timezone_offset_minutes:+d}m)")
    print(f"   {_yes(allowed)}  {reason}")
    if not allowed:
        print(
            "\n   Verdict: OUTSIDE THE PLAYBOOK WINDOWS. The engine does not even\n"
            "   look for setups here, so it will never alert on this bar."
        )
        return 0

    h4 = adapter.get_candles(code, Timeframe.H4, count=H4_BARS, end=moment, include_forming=False)
    m15 = adapter.get_candles(code, Timeframe.M15, count=M15_BARS, end=moment, include_forming=False)
    m5 = adapter.get_candles(code, Timeframe.M5, count=M5_BARS, end=moment, include_forming=False)
    print(f"   bars: H4 {len(h4)}  M15 {len(m15)}  M5 {len(m5)}")

    bundle = analyze(code, h4, m15, m5, smc, as_of=moment)

    bias = bundle.bias
    print(f"\n2. H4 bias: {bias.bias.value}  (trend {bias.trend.value})")
    for note in (bias.reasons or ())[:3]:
        print(f"   - {note}")

    print(f"\n3. M15 structure: {bundle.structure.trend.value}")
    events = bundle.structure.events
    kinds = [str(getattr(e, "kind", "")).upper() for e in events]
    bos = [k for k in kinds if "BOS" in k and "CHOCH" not in k]
    choch = [k for k in kinds if "CHOCH" in k]
    print(f"   structure events: {len(events)}  BOS: {len(bos)}  CHoCH: {len(choch)}")
    last = bundle.structure.last_event
    if last is not None:
        print(f"   last event: {getattr(last, 'kind', '?')} at {getattr(last, 'break_time', '?')}")
    print(f"   order blocks: {len(bundle.order_blocks)}  open FVGs: {len(bundle.fair_value_gaps)}")

    setup = bundle.setup
    print("\n4. setup candidate")
    if setup is None:
        print("   none built: no aligned BOS + fresh order block combination.")
        print("\n   Verdict: NO SETUP. The move you traded was not a BOS+order-block")
        print("   sequence the model recognises on M15.")
        if bundle.conflicts:
            for conflict in bundle.conflicts[:3]:
                print(f"   conflict: {conflict.kind}: {conflict.detail}")
        return 0

    print(f"   {setup.setup_id}")
    print(f"   direction {setup.direction.value}  valid={setup.valid}  valid_until {setup.valid_until:%Y-%m-%d %H:%M} UTC")
    gates = [
        ("trade window", setup.trade_window_ok),
        ("liquidity sweep", setup.liquidity_sweep),
        ("inducement / IDM", setup.inducement_found),
        ("FVG in order block", setup.ob_has_fvg),
        ("premium/discount", setup.premium_discount_ok),
        ("continuation", setup.continuation_ok),
        ("next zone clear", setup.next_zone_clear),
    ]
    for label, flag in gates:
        print(f"   {label:22s} {_yes(flag)}")
    if setup.no_trade_reason:
        print(f"   no-trade reason: {setup.no_trade_reason}")
    for note in setup.reasons[:4]:
        print(f"   - {note}")

    confirmation = bundle.confirmation
    print("\n5. M5 entry confirmation")
    if confirmation is None:
        print("   not evaluated (setup invalid)")
    else:
        checks = [
            ("reached the zone", confirmation.reached_zone),
            ("rejection candle", confirmation.rejection_ok),
            ("micro BOS", confirmation.micro_bos_ref is not None),
            ("spread", confirmation.spread_ok),
            ("volatility", confirmation.volatility_ok),
            ("setup still valid", confirmation.setup_still_valid),
            ("trade window", confirmation.trade_window_ok),
            ("SPD (discount/premium)", confirmation.spd_ok),
        ]
        for label, flag in checks:
            print(f"   {label:24s} {_yes(flag)}")
        print(f"   ENTRY CONFIRMED: {_yes(confirmation.entry_confirmed)}")
        for note in confirmation.reasons[:4]:
            print(f"   - {note}")

    print()
    if setup.valid and confirmation is not None and confirmation.entry_confirmed:
        print("   Verdict: THE ENGINE WOULD TAKE THIS. If no alert reached you,")
        print("   the block is downstream: risk sizing, the news gate, the market")
        print("   hours gate, or delivery.")
    elif not setup.valid:
        print("   Verdict: setup rejected at the M15 stage, see the FAIL gates above.")
    else:
        print("   Verdict: setup valid but the M5 entry never confirmed at this bar.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeigis-explain",
        description="Explain the engine's decision for one symbol at one moment.",
    )
    parser.add_argument("--symbol", required=True, help="Deriv code or display name, e.g. frxGBPUSD or GBP/USD")
    parser.add_argument(
        "--at",
        required=True,
        help="Moment to inspect, local playbook time, e.g. '2026-12-12 09:30'",
    )
    parser.add_argument("--preset", choices=PRESET_NAMES, default="tradeable_tcr_hours")
    parser.add_argument(
        "--offset-minutes",
        type=int,
        default=60,
        help="Local UTC offset of --at, +60 for WAT (default)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    moment = _parse_moment(args.at, args.offset_minutes)
    config = load_analyst_config()
    adapter = build_deriv_adapter(config)
    return explain(args.symbol, moment, args.preset, adapter)


if __name__ == "__main__":
    sys.exit(main())
