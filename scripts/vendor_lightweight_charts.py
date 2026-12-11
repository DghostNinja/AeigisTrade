#!/usr/bin/env python
"""Download and sanitize the TradingView Lightweight Charts standalone build.

Run once at build time. The result is committed under
``src/aeigis/dashboard/assets`` and inlined into the dashboard HTML, so the
dashboard never needs a CDN for candlestick charts.

Usage::

    .venv/bin/python scripts/vendor_lightweight_charts.py
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

VERSION = "4.2.3"
URL = (
    "https://unpkg.com/lightweight-charts@"
    f"{VERSION}/dist/lightweight-charts.standalone.production.js"
)
TARGET = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "aeigis"
    / "dashboard"
    / "assets"
    / "lightweight-charts.standalone.production.js"
)
DASHES = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")


def main() -> int:
    with urllib.request.urlopen(URL, timeout=60) as response:
        text = response.read().decode("utf-8")
    for char in DASHES:
        text = text.replace(char, "-")
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(text, encoding="utf-8")
    print(f"Wrote {len(text)} characters to {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
