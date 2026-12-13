"""Live watchlist monitor for the analyst delivery layer.

For each watched Deriv symbol the monitor fetches closed H4/M15/M5 candles,
runs the production multi-timeframe SMC pipeline, builds a risk-approved plan
from any confirmed setup and delivers it through a notifier. It never places an
order. Per-symbol failures are logged and skipped so the loop never crashes.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Callable, Optional, Sequence

from aeigis.adapters.deriv import DerivAdapter
from aeigis.adapters.errors import DataUnavailableError
from aeigis.adapters.retry import with_retries
from aeigis.analyst.config import AnalystConfig, WatchItem
from aeigis.analyst.dedupe import DedupeStore, setup_key
from aeigis.analyst.format import format_plan_message
from aeigis.analyst.journal import AnalystJournal
from aeigis.analyst.notify import Notifier
from aeigis.analyst.plan import TradePlan, build_plan
from aeigis.context.service import news_events_for_risk
from aeigis.contracts.enums import Timeframe
from aeigis.contracts.market import Candle
from aeigis.contracts.timestamps import ensure_utc, now_utc
from aeigis.data.freshness import candle_fresh
from aeigis.sessions.market_hours import market_status
from aeigis.smc.config import SMCPresets, SMCConfig
from aeigis.smc.mtf import analyze
from aeigis.smc.utils import closed_candles

H4_COUNT = 240
M15_COUNT = 400
M5_COUNT = 600
_STRATEGY_TIMEFRAMES = (Timeframe.H4, Timeframe.M15, Timeframe.M5)


@dataclass(frozen=True)
class MonitorResult:
    symbol: str
    status: str
    detail: str = ""
    plan: Optional[TradePlan] = None


def build_deriv_adapter(config: AnalystConfig) -> DerivAdapter:
    """Construct the read-only Deriv market data adapter."""
    return DerivAdapter(
        config.deriv_api_token or "",
        config.deriv_app_id or "",
        account_id=config.deriv_account_id,
        demo=config.deriv_demo,
        rest_url=config.deriv_rest_url,
        public_ws_url=config.deriv_public_ws_url,
        timeout=config.http_timeout_seconds,
        max_retries=config.max_retries,
    )


class AnalystMonitor:
    def __init__(
        self,
        config: AnalystConfig,
        *,
        adapter,
        notifier: Notifier,
        dedupe: Optional[DedupeStore] = None,
        journal: Optional[AnalystJournal] = None,
        smc_config: Optional[SMCConfig] = None,
        logger: Optional[logging.Logger] = None,
        now_fn: Callable[[], datetime] = now_utc,
    ) -> None:
        self.config = config
        self.adapter = adapter
        self.notifier = notifier
        self.dedupe = dedupe or DedupeStore(config.dedupe_path)
        self.journal = journal or AnalystJournal(
            config.journal_db_path, logger=logger
        )
        if smc_config is not None:
            self.smc_config = smc_config
        elif getattr(config, "smc_preset", "tcr") == "tcr":
            self.smc_config = SMCPresets.tcr()
        else:
            _name = str(getattr(config, "smc_preset", "tcr")).strip().lower()
            _builder = getattr(SMCPresets, _name, None)
            self.smc_config = _builder() if callable(_builder) else SMCPresets.legacy()
        self._logger = logger or logging.getLogger(__name__)
        self._now = now_fn

    # ------------------------------------------------------------------ public
    def run_once(
        self, symbols: Optional[Sequence[str]] = None
    ) -> list[MonitorResult]:
        now = ensure_utc(self._now())
        items = self._select_items(symbols)
        news = self._load_news()
        results: list[MonitorResult] = []
        for item in items:
            try:
                results.append(self._process(item, now, news))
            except Exception as exc:  # noqa: BLE001 - one symbol must not stop loop
                self._logger.warning(
                    "analyst %s failed (%s)",
                    item.symbol,
                    type(exc).__name__,
                )
                results.append(
                    MonitorResult(
                        symbol=item.symbol,
                        status="ERROR",
                        detail=type(exc).__name__,
                    )
                )
        return results

    # ----------------------------------------------------------------- selection
    def _select_items(
        self, symbols: Optional[Sequence[str]]
    ) -> tuple[WatchItem, ...]:
        if not symbols:
            return self.config.watchlist
        wanted = {str(symbol).strip().lower() for symbol in symbols if symbol}
        selected = [
            item
            for item in self.config.watchlist
            if item.symbol.lower() in wanted
            or item.display_name.lower() in wanted
            or item.chart_symbol.lower() in wanted
        ]
        known = {item.symbol.lower() for item in selected}
        for raw in symbols:
            code = str(raw).strip()
            if not code or code.lower() in known:
                continue
            selected.append(WatchItem.from_code(code))
            known.add(code.lower())
        return tuple(selected)

    # --------------------------------------------------------------------- news
    def _load_news(self):
        path = self.config.context_db_path
        if not path:
            return ()
        try:
            return tuple(news_events_for_risk(path))
        except Exception as exc:  # noqa: BLE001 - context is optional
            self._logger.debug(
                "analyst context read failed (%s)", type(exc).__name__
            )
            return ()

    # ------------------------------------------------------------------ fetching
    def _fetch_closed(
        self,
        symbol: str,
        timeframe: Timeframe,
        count: int,
        now: datetime,
    ) -> tuple[Candle, ...]:
        def fetch():
            return self.adapter.get_candles(
                symbol, timeframe, count=count, include_forming=False
            )

        raw = with_retries(
            fetch,
            max_retries=self.config.max_retries,
            what=f"{symbol} {timeframe.value} candles",
        )
        bucket: dict[datetime, Candle] = {}
        for candle in raw:
            if candle.timeframe is not timeframe or not candle.is_closed:
                continue
            if candle.close_time > now:
                continue
            if int(candle.open_time.timestamp()) % timeframe.seconds != 0:
                continue
            bucket[candle.open_time] = candle
        ordered = tuple(bucket[key] for key in sorted(bucket))
        if not ordered:
            raise DataUnavailableError(
                f"no closed {timeframe.value} candles for {symbol}"
            )
        return ordered[-count:]

    def _spread(self, symbol: str) -> Optional[Decimal]:
        try:
            return self.adapter.get_ticker(symbol).spread
        except Exception as exc:  # noqa: BLE001 - spread is optional context
            self._logger.debug(
                "ticker unavailable for %s (%s)", symbol, type(exc).__name__
            )
            return None

    # ----------------------------------------------------------------- processing
    def _process(
        self, item: WatchItem, now: datetime, news: Sequence
    ) -> MonitorResult:
        if not self.config.ignore_market_gate:
            is_open, market_reason = market_status(item.symbol, now)
            if not is_open:
                detail = f"market closed: {market_reason}"
                self._logger.info(
                    "analyst %s NO_TRADE: %s", item.symbol, detail
                )
                return MonitorResult(
                    symbol=item.symbol,
                    status="NO_TRADE",
                    detail=detail,
                )

        spec = with_retries(
            lambda: self.adapter.get_symbol_spec(item.symbol),
            max_retries=self.config.max_retries,
            what=f"{item.symbol} spec",
        )
        h4 = self._fetch_closed(item.symbol, Timeframe.H4, H4_COUNT, now)
        m15 = self._fetch_closed(item.symbol, Timeframe.M15, M15_COUNT, now)
        m5 = self._fetch_closed(item.symbol, Timeframe.M5, M5_COUNT, now)

        if not self.config.ignore_market_gate:
            for timeframe, candles in zip(
                _STRATEGY_TIMEFRAMES, (h4, m15, m5)
            ):
                fresh, detail = candle_fresh(
                    candles[-1].close_time,
                    timeframe.seconds,
                    now,
                    tolerance=self.config.freshness_tolerance,
                )
                if not fresh:
                    reason = f"stale data: {timeframe.value} {detail}"
                    self._logger.info(
                        "analyst %s NO_TRADE: %s", item.symbol, reason
                    )
                    return MonitorResult(
                        symbol=item.symbol,
                        status="NO_TRADE",
                        detail=reason,
                    )

        spread = self._spread(item.symbol)
        bundle = analyze(
            item.symbol,
            h4,
            m15,
            m5,
            self.smc_config,
            as_of=now,
            spread_ok=True,
        )
        setup = bundle.setup
        confirmation = bundle.confirmation
        if setup is None:
            return MonitorResult(
                symbol=item.symbol, status="NO_TRADE", detail="no setup"
            )
        if not setup.valid:
            return MonitorResult(
                symbol=item.symbol,
                status="NO_TRADE",
                detail="setup invalid: " + "; ".join(setup.reasons[-2:]),
            )
        if confirmation is None or not confirmation.entry_confirmed:
            return MonitorResult(
                symbol=item.symbol,
                status="NO_TRADE",
                detail="M5 entry not confirmed",
            )

        key = setup_key(item.symbol, setup.timeframe.value, setup.setup_id)
        if not self.dedupe.should_alert(
            key,
            now=now,
            valid_until=setup.valid_until,
            cooldown_seconds=self.config.alert_interval,
        ):
            return MonitorResult(
                symbol=item.symbol,
                status="DUPLICATE",
                detail="setup already delivered",
            )

        plan = build_plan(
            bundle,
            closed_candles(m5, now),
            spec,
            balance=self.config.account_balance,
            risk_pct=self.config.risk_pct,
            as_of=now,
            display_name=item.display_name,
            chart_symbol=item.chart_symbol,
            dashboard_base=self.config.dashboard_base,
            smc_config=self.smc_config,
            news_events=news,
            news_filter_enabled=self.config.news_filter_enabled,
            news_window_minutes=self.config.news_window_minutes,
            news_min_impact=self.config.news_min_impact,
            spread=spread,
            slippage_per_side=self.config.slippage_per_side,
            reward_multiple=self.config.reward_multiple,
            sl_buffer=self.config.sl_buffer,
            venue=spec.venue,
        )
        if plan is None:
            return MonitorResult(
                symbol=item.symbol,
                status="NO_TRADE",
                detail="risk engine rejected the plan",
            )

        message = format_plan_message(plan)
        delivery = self.notifier.send(message)
        if not delivery.delivered:
            return MonitorResult(
                symbol=item.symbol,
                status="SEND_FAILED",
                detail=delivery.detail,
                plan=plan,
            )

        self.dedupe.mark_sent(key, now=now, valid_until=setup.valid_until)
        self.journal.record_plan(plan)
        self._logger.info(
            "analyst alert delivered for %s %s (%s)",
            item.symbol,
            plan.direction_label,
            delivery.channel,
        )
        return MonitorResult(
            symbol=item.symbol,
            status="DRY_RUN" if delivery.channel == "dry-run" else "SENT",
            detail=delivery.detail,
            plan=plan,
        )


def run_once(
    config: AnalystConfig,
    *,
    adapter,
    notifier: Notifier,
    symbols: Optional[Sequence[str]] = None,
    dedupe: Optional[DedupeStore] = None,
    journal: Optional[AnalystJournal] = None,
    smc_config: Optional[SMCConfig] = None,
    logger: Optional[logging.Logger] = None,
    now_fn: Callable[[], datetime] = now_utc,
) -> list[MonitorResult]:
    """Module-level convenience wrapper around ``AnalystMonitor.run_once``."""
    monitor = AnalystMonitor(
        config,
        adapter=adapter,
        notifier=notifier,
        dedupe=dedupe,
        journal=journal,
        smc_config=smc_config,
        logger=logger,
        now_fn=now_fn,
    )
    return monitor.run_once(symbols)
