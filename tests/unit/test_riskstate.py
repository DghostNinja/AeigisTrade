"""Durable risk state, one-way kill switch and server-hydrated inputs (P0-4)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from aeigis.contracts.account import AccountSnapshot
from aeigis.contracts.enums import Side, Venue
from aeigis.risk import RiskConfig
from aeigis.riskstate import (
    ExecutionAssumptions,
    HydrationError,
    KillSwitchNotEngaged,
    KillSwitchResetDenied,
    MarketDataStatus,
    RiskInputBuilder,
    RiskStateStore,
    RiskStateTamperedError,
    StaticAccountSource,
    StaticMarketSource,
    StaticSymbolSpecSource,
    TradeIntent,
)
from tests.unit.risk_fixtures import make_position, make_spec

UTC = timezone.utc
NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)


def _account(
    *,
    equity: str = "10000",
    balance: str = "10000",
    free_margin: str | None = None,
    positions=(),
    timestamp: datetime = NOW,
) -> AccountSnapshot:
    return AccountSnapshot(
        account_id="acct-1",
        currency="USD",
        equity=Decimal(equity),
        balance=Decimal(balance),
        margin_used=Decimal("0"),
        free_margin=Decimal(free_margin or equity),
        leverage=Decimal("30"),
        open_positions=list(positions),
        timestamp=timestamp,
    )


class TestRiskStateStore:
    def test_counters_peak_equity_and_precision(self, tmp_path) -> None:
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            store.record_account_snapshot(
                "acct", equity=Decimal("10000"), balance=Decimal("10000"), as_of=NOW
            )
            snap = store.record_trade_close(
                "acct",
                pnl=Decimal("-100.25"),
                volume=Decimal("0.10"),
                closed_at=NOW,
            )
            assert snap.realized_pnl_day == Decimal("-100.25")
            assert snap.realized_pnl_week == Decimal("-100.25")
            assert snap.consecutive_losses == 1
            assert snap.previous_trade_volume == Decimal("0.10")

            snap = store.record_trade_close(
                "acct", pnl=Decimal("50"), volume=Decimal("0.20"), closed_at=NOW
            )
            assert snap.realized_pnl_day == Decimal("-50.25")
            assert snap.consecutive_losses == 0

            snap = store.record_account_snapshot(
                "acct", equity=Decimal("10500"), balance=Decimal("10500"), as_of=NOW
            )
            assert snap.peak_equity == Decimal("10500")
            snap = store.record_account_snapshot(
                "acct", equity=Decimal("9000"), balance=Decimal("9000"), as_of=NOW
            )
            assert snap.peak_equity == Decimal("10500")
            assert Decimal("14.28") < snap.drawdown_from_peak < Decimal("14.29")

    def test_daily_and_weekly_rollover(self, tmp_path) -> None:
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            store.record_account_snapshot(
                "acct", equity=Decimal("10000"), balance=Decimal("10000"), as_of=NOW
            )
            store.record_trade_close(
                "acct", pnl=Decimal("-100"), volume=Decimal("0.1"), closed_at=NOW
            )
            next_day = NOW + timedelta(days=1)
            snap = store.record_trade_close(
                "acct",
                pnl=Decimal("-50"),
                volume=Decimal("0.1"),
                closed_at=next_day,
            )
            assert snap.realized_pnl_day == Decimal("-50")
            assert snap.realized_pnl_week == Decimal("-150")
            next_week = NOW + timedelta(days=7)
            snap = store.record_trade_close(
                "acct",
                pnl=Decimal("-20"),
                volume=Decimal("0.1"),
                closed_at=next_week,
            )
            assert snap.realized_pnl_day == Decimal("-20")
            assert snap.realized_pnl_week == Decimal("-20")

    def test_position_snapshot_is_replaced_atomically(self, tmp_path) -> None:
        positions = (
            make_position(symbol="EUR/USD"),
            make_position(symbol="GBP/USD", entry_price="1.2500"),
        )
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            store.sync_account(
                "acct",
                equity=Decimal("10000"),
                balance=Decimal("10000"),
                positions=positions,
                as_of=NOW,
            )
            assert len(store.get_open_positions("acct")) == 2
            store.replace_positions("acct", positions[:1], as_of=NOW)
            stored = store.get_open_positions("acct")
            assert [p.symbol for p in stored] == ["EUR/USD"]

    def test_session_counters(self, tmp_path) -> None:
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            store.increment_session_counter(
                "acct", "s1", "proposals", updated_at=NOW
            )
            store.increment_session_counter(
                "acct", "s1", "proposals", updated_at=NOW
            )
            counters = store.increment_session_counter(
                "acct", "s1", "trades", updated_at=NOW
            )
            assert counters.proposals == 2
            assert counters.trades == 1
            assert counters.approved == 0
            with pytest.raises(ValueError):
                store.increment_session_counter(
                    "acct", "s1", "not_a_counter", updated_at=NOW
                )

    def test_direct_state_tamper_is_detected(self, tmp_path) -> None:
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            store.record_account_snapshot(
                "acct", equity=Decimal("10000"), balance=Decimal("10000"), as_of=NOW
            )
            store.record_trade_close(
                "acct", pnl=Decimal("-100"), volume=Decimal("0.1"), closed_at=NOW
            )
            store._conn.execute(
                "UPDATE risk_state SET realized_pnl_day = '-9999' WHERE state_key = 'acct'"
            )
            store._conn.commit()
            with pytest.raises(RiskStateTamperedError):
                store.get_state("acct")


class TestKillSwitch:
    def test_one_way_persistence_across_restart(self, tmp_path) -> None:
        db = str(tmp_path / "risk.db")
        with RiskStateStore(db) as store:
            store.engage_kill_switch(
                actor="operator", reason="manual halt", occurred_at=NOW
            )
            assert store.is_kill_switch_engaged()
            # Idempotent engage records no second event.
            store.engage_kill_switch(
                actor="operator", reason="again", occurred_at=NOW
            )
            assert len(store.kill_switch_events()) == 1

        with RiskStateStore(db) as store:
            status = store.kill_switch_status()
            assert status.engaged and status.armed
            assert status.engaged_by == "operator"
            store.reset_kill_switch(
                actor="human-reviewer",
                reason="incident closed",
                occurred_at=NOW + timedelta(minutes=5),
                human_authorized=True,
            )
            assert not store.is_kill_switch_engaged()

        with RiskStateStore(db) as store:
            assert not store.is_kill_switch_engaged()
            # A later engage still works (one-way until explicit reset).
            store.kill_switch.engage(
                actor="operator", reason="second halt", occurred_at=NOW
            )
            assert store.kill_switch.is_engaged()

    def test_reset_requires_human_authorization(self, tmp_path) -> None:
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            store.engage_kill_switch(
                actor="operator", reason="halt", occurred_at=NOW
            )
            with pytest.raises(KillSwitchResetDenied):
                store.reset_kill_switch(
                    actor="bot",
                    reason="try to disarm",
                    occurred_at=NOW,
                    human_authorized=False,
                )
            assert store.is_kill_switch_engaged()
            assert len(store.kill_switch_events()) == 1

    def test_reset_when_disarmed_is_rejected(self, tmp_path) -> None:
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            with pytest.raises(KillSwitchNotEngaged):
                store.reset_kill_switch(
                    actor="human",
                    reason="nothing to do",
                    occurred_at=NOW,
                )

    def test_event_log_is_append_only(self, tmp_path) -> None:
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            store.engage_kill_switch(
                actor="operator", reason="halt", occurred_at=NOW
            )
            with pytest.raises(sqlite3.DatabaseError):
                store._conn.execute(
                    "UPDATE kill_switch_events SET actor = 'attacker'"
                )
            with pytest.raises(sqlite3.DatabaseError):
                store._conn.execute("DELETE FROM kill_switch_events")
            assert store.is_kill_switch_engaged()


class TestHydration:
    def _builder(self, store: RiskStateStore, *, account, market, specs, config=None):
        return RiskInputBuilder(
            store=store,
            account_source=StaticAccountSource(account),
            market_source=StaticMarketSource(market),
            spec_source=StaticSymbolSpecSource(specs),
            config=config or RiskConfig(),
            state_key="acct",
        )

    def test_server_state_hydrates_request_not_caller(self, tmp_path) -> None:
        eur = make_spec()
        gbp = make_spec(
            symbol="GBP/USD",
            base_asset="GBP",
            contract_size=Decimal("100000"),
        )
        positions = (
            make_position(symbol="EUR/USD", volume="0.05", entry_price="1.1050"),
            make_position(symbol="GBP/USD", volume="0.02", entry_price="1.2500"),
        )
        account = _account(equity="9500", balance="9500", positions=positions)
        market = {
            ("EUR/USD", Venue.OANDA): MarketDataStatus(
                market_data_time=NOW, data_complete=True
            )
        }
        specs = {("EUR/USD", Venue.OANDA): eur, ("GBP/USD", Venue.OANDA): gbp}

        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            store.record_account_snapshot(
                "acct", equity=Decimal("10000"), balance=Decimal("10000"), as_of=NOW
            )
            store.record_trade_close(
                "acct", pnl=Decimal("-300"), volume=Decimal("0.2"), closed_at=NOW
            )
            store.record_trade_close(
                "acct", pnl=Decimal("-200"), volume=Decimal("0.2"), closed_at=NOW
            )
            store.engage_kill_switch(
                actor="ops", reason="drill", occurred_at=NOW
            )
            builder = self._builder(
                store, account=account, market=market, specs=specs
            )
            intent = TradeIntent(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                side=Side.LONG,
                entry_price=Decimal("1.1000"),
                stop_loss=Decimal("1.0950"),
                take_profit=Decimal("1.1100"),
            )
            ctx = builder.build(intent, as_of=NOW)
            req = ctx.request
            assert req.equity == Decimal("9500")
            assert req.balance == Decimal("9500")
            assert req.realized_pnl_today == Decimal("-500")
            assert req.realized_pnl_week == Decimal("-500")
            assert len(req.recent_outcomes) == 2
            assert req.previous_trade_volume == Decimal("0.2")
            assert req.peak_equity == Decimal("10000")
            assert req.kill_switch is True
            assert ctx.kill_switch_engaged is True
            assert req.open_positions == positions
            # 0.05*1.1050*100000 + 0.02*1.2500*100000
            assert req.existing_exposure == Decimal("8025.000")
            assert req.market_data_time == NOW
            assert ctx.sources["risk_state"] == "sqlite"
            decision = ctx.evaluate()
            assert decision.approved is False
            assert any(c.check_id == "kill_switch" for c in decision.failed_checks)
            # Durable snapshot was refreshed server-side.
            assert store.get_state("acct").equity == Decimal("9500")
            assert len(store.get_open_positions("acct")) == 2

    def test_freshness_and_positions_come_from_server_sources(self, tmp_path) -> None:
        account = _account()
        specs = {("EUR/USD", Venue.OANDA): make_spec()}
        market = {
            ("EUR/USD", Venue.OANDA): MarketDataStatus(
                market_data_time=NOW, data_complete=True
            )
        }
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            builder = self._builder(
                store, account=account, market=market, specs=specs
            )
            intent = TradeIntent(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                side=Side.LONG,
                entry_price=Decimal("1.1000"),
                stop_loss=Decimal("1.0950"),
                take_profit=Decimal("1.1100"),
            )
            decision = builder.build(intent, as_of=NOW).evaluate()
            assert decision.approved is True

    def test_stale_server_data_rejects_trade(self, tmp_path) -> None:
        account = _account()
        specs = {("EUR/USD", Venue.OANDA): make_spec()}
        market = {
            ("EUR/USD", Venue.OANDA): MarketDataStatus(
                market_data_time=NOW - timedelta(minutes=5), data_complete=True
            )
        }
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            builder = self._builder(
                store, account=account, market=market, specs=specs
            )
            intent = TradeIntent(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                side=Side.LONG,
                entry_price=Decimal("1.1000"),
                stop_loss=Decimal("1.0950"),
                take_profit=Decimal("1.1100"),
            )
            decision = builder.build(intent, as_of=NOW).evaluate()
            assert decision.approved is False
            assert any(c.check_id == "data_freshness" for c in decision.failed_checks)

    def test_callers_cannot_supply_risk_state(self) -> None:
        with pytest.raises(ValidationError):
            TradeIntent(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                side=Side.LONG,
                entry_price=Decimal("1.10"),
                stop_loss=Decimal("1.09"),
                take_profit=Decimal("1.12"),
                kill_switch=False,
            )
        with pytest.raises(ValidationError):
            TradeIntent(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                side=Side.LONG,
                entry_price=Decimal("1.10"),
                stop_loss=Decimal("1.09"),
                take_profit=Decimal("1.12"),
                realized_pnl_today=Decimal("0"),
            )

    def test_missing_position_spec_fails_safe(self, tmp_path) -> None:
        positions = (make_position(symbol="GBP/USD", entry_price="1.2500"),)
        account = _account(positions=positions)
        specs = {("EUR/USD", Venue.OANDA): make_spec()}
        market = {
            ("EUR/USD", Venue.OANDA): MarketDataStatus(
                market_data_time=NOW, data_complete=True
            )
        }
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            builder = self._builder(
                store, account=account, market=market, specs=specs
            )
            intent = TradeIntent(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                side=Side.LONG,
                entry_price=Decimal("1.1000"),
                stop_loss=Decimal("1.0950"),
                take_profit=Decimal("1.1100"),
            )
            with pytest.raises(HydrationError):
                builder.build(intent, as_of=NOW)

    def test_execution_assumptions_are_server_owned(self, tmp_path) -> None:
        account = _account()
        specs = {("EUR/USD", Venue.OANDA): make_spec(spread_typical=Decimal("0.0002"))}
        market = {
            ("EUR/USD", Venue.OANDA): MarketDataStatus(
                market_data_time=NOW, data_complete=True
            )
        }
        with RiskStateStore(str(tmp_path / "risk.db")) as store:
            builder = RiskInputBuilder(
                store=store,
                account_source=StaticAccountSource(account),
                market_source=StaticMarketSource(market),
                spec_source=StaticSymbolSpecSource(specs),
                state_key="acct",
                execution=ExecutionAssumptions(
                    spread=Decimal("0.0003"),
                    commission_per_lot=Decimal("5"),
                    slippage_per_side=Decimal("0.0001"),
                ),
            )
            intent = TradeIntent(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                side=Side.LONG,
                entry_price=Decimal("1.1000"),
                stop_loss=Decimal("1.0950"),
                take_profit=Decimal("1.1100"),
            )
            req = builder.build(intent, as_of=NOW).request
            assert req.spread == Decimal("0.0003")
            assert req.commission_per_lot == Decimal("5")
            assert req.slippage_per_side == Decimal("0.0001")
