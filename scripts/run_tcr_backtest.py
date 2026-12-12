#!/usr/bin/env python
"""Run the TCR backtest against recent live Deriv candles.

Usage::

    python scripts/run_tcr_backtest.py --days 21

Read-only market data; no orders are placed.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from aeigis.backtest.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
