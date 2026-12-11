"""Command line human approval gate (Phase 9).

The CLI operates on the existing durable ``ApprovalStore`` and writes the
hash-chained journal audit through ``TradeApprovalService``. It never approves
a risk-REJECTED proposal and it never places or simulates an order.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Optional, Sequence, TextIO

from aeigis.approval.models import (
    ApprovalAlreadyDecided,
    ApprovalCancelled,
    ApprovalError,
    ApprovalNotFound,
    ApprovalRecord,
    ApprovalStatus,
    HumanApprovalRequired,
    RiskRejectedCannotBeApproved,
)
from aeigis.approval.proposals import record_trade_proposal
from aeigis.approval.service import TradeApprovalService
from aeigis.approval.store import ApprovalStore
from aeigis.backtest.proposals import TradeProposal
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import SymbolSpec
from aeigis.contracts.timestamps import ensure_utc
from aeigis.journal.store import JournalStore
from aeigis.modes.models import OperatingMode
from aeigis.notify.channels import ConsoleChannel
from aeigis.notify.dispatcher import AlertDispatcher
from aeigis.risk.config import RiskConfig
from aeigis.risk.engine import evaluate
from aeigis.risk.models import RiskRequest

DEFAULT_APPROVAL_DB = "data/aeigis_approvals.db"
_FIAT = frozenset(
    {"USD", "EUR", "GBP", "JPY", "AUD", "CHF", "CAD", "NZD", "CNH", "HKD"}
)


def _default_db_path(explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    env = os.environ.get("AEIGIS_APPROVAL_DB") or os.environ.get("AEIGIS_DB_PATH")
    return env or DEFAULT_APPROVAL_DB


def _default_journal_db(explicit: Optional[str], approval_db: str) -> str:
    if explicit:
        return explicit
    return (
        os.environ.get("AEIGIS_JOURNAL_DB")
        or os.environ.get("AEIGIS_APPROVAL_JOURNAL_DB")
        or approval_db
    )


def _decimal_arg(value: str) -> Decimal:
    try:
        return Decimal(str(value).strip())
    except Exception as exc:  # noqa: BLE001 - argparse wants ArgumentTypeError
        raise argparse.ArgumentTypeError(f"invalid decimal: {value!r}") from exc


def _side_arg(value: str) -> Side:
    if isinstance(value, Side):
        return value
    try:
        return Side(str(value).strip().upper())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("side must be LONG or SHORT") from exc


def _venue_arg(value: str) -> Venue:
    if isinstance(value, Venue):
        return value
    try:
        return Venue(str(value).strip().upper())
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "venue must be OANDA, CCXT, DERIV or MT5"
        ) from exc


def _mode_arg(value: str) -> OperatingMode:
    if isinstance(value, OperatingMode):
        return value
    try:
        return OperatingMode(str(value).strip().upper())
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "mode must be RESEARCH, PAPER or LIVE"
        ) from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeigis-approval",
        description=(
            "Human trade-approval gate over the durable approval store. "
            "No command places an order."
        ),
    )
    parser.add_argument(
        "--db",
        default=None,
        help=(
            "Approval SQLite path. Default: AEIGIS_APPROVAL_DB, "
            f"AEIGIS_DB_PATH or {DEFAULT_APPROVAL_DB}."
        ),
    )
    parser.add_argument(
        "--journal-db",
        default=None,
        help="Journal/audit SQLite path. Default: AEIGIS_JOURNAL_DB or --db.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    pending = sub.add_parser(
        "pending", help="List proposals waiting for a human decision."
    )
    pending.add_argument("--json", action="store_true", help="Emit JSON.")

    show = sub.add_parser("show", help="Show one proposal and its decision trail.")
    show.add_argument("proposal_id")
    show.add_argument("--json", action="store_true", help="Emit JSON.")

    approve = sub.add_parser("approve", help="Approve a pending proposal.")
    approve.add_argument("proposal_id")
    approve.add_argument(
        "--actor", required=True, help="Non-empty human actor name."
    )
    approve.add_argument("--reason", default="", help="Optional decision reason.")

    reject = sub.add_parser("reject", help="Reject a pending proposal.")
    reject.add_argument("proposal_id")
    reject.add_argument(
        "--actor", required=True, help="Non-empty human actor name."
    )
    reject.add_argument("--reason", required=True, help="Reason for rejection.")

    for name in ("propose", "sample"):
        propose = sub.add_parser(
            name,
            help="Create a demo PENDING_APPROVAL proposal (risk-validated).",
        )
        propose.add_argument("--symbol", required=True, help="e.g. EUR/USD")
        propose.add_argument("--side", required=True, type=_side_arg)
        propose.add_argument("--entry", required=True, type=_decimal_arg)
        propose.add_argument("--sl", required=True, type=_decimal_arg)
        propose.add_argument("--tp", required=True, type=_decimal_arg)
        propose.add_argument("--size", required=True, type=_decimal_arg)
        propose.add_argument("--equity", type=_decimal_arg, default=Decimal("10000"))
        propose.add_argument("--venue", type=_venue_arg, default=None)
        propose.add_argument("--mode", type=_mode_arg, default=OperatingMode.PAPER)
        propose.add_argument("--proposal-id", default=None)
        propose.add_argument("--reason", default=None)
    return parser


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _rationale(service: TradeApprovalService, proposal_id: str) -> tuple[str, ...]:
    for event in service.store.events(proposal_id):
        rationale = event.payload.get("rationale")
        if rationale:
            return tuple(str(item) for item in rationale)
    return ()


def _record_dict(
    record: ApprovalRecord, rationale: Sequence[str]
) -> dict[str, object]:
    data = record.model_dump(mode="json")
    data["rationale"] = list(rationale)
    return data


def _risk_verdict_text(record: ApprovalRecord) -> str:
    verdict = "APPROVED" if record.risk_approved else "REJECTED"
    failed = [
        str(check.get("check_id"))
        for check in record.risk_verdict.get("failed_checks", [])
    ]
    if failed:
        return f"{verdict} (failed: {', '.join(failed)})"
    return verdict


def _record_lines(
    record: ApprovalRecord, rationale: Sequence[str]
) -> list[str]:
    lines = [
        f"proposal_id: {record.proposal_id}",
        f"status: {record.status.value}",
        f"instrument: {record.symbol}",
        f"venue: {record.venue.value}",
        f"side: {record.side.value}",
        f"entry: {record.entry_price}",
        f"stop_loss: {record.stop_loss if record.stop_loss is not None else '-'}",
        f"take_profit: {record.take_profit if record.take_profit is not None else '-'}",
        f"size: {record.volume if record.volume is not None else '-'}",
        f"monetary_risk: {record.monetary_risk if record.monetary_risk is not None else '-'}",
        f"r_multiple: {record.rr if record.rr is not None else '-'}",
        f"risk_verdict: {_risk_verdict_text(record)}",
        f"reason: {'; '.join(rationale) if rationale else '-'}",
        f"created_at: {record.created_at.isoformat()}",
        f"submitted_by: {record.submitted_by}",
    ]
    if record.decided_at is not None:
        lines.extend(
            [
                f"decided_at: {record.decided_at.isoformat()}",
                f"decided_by: {record.decided_by or '-'}",
                f"decision_reason: {record.decision_reason or '-'}",
            ]
        )
    if record.data_reference:
        lines.append(f"data_reference: {record.data_reference}")
    if record.strategy_version:
        lines.append(f"strategy_version: {record.strategy_version}")
    return lines


def _print_record(
    record: ApprovalRecord,
    rationale: Sequence[str],
    *,
    stdout: TextIO,
    as_json: bool,
    events: Optional[Sequence[object]] = None,
) -> None:
    if as_json:
        payload = _record_dict(record, rationale)
        if events is not None:
            payload["events"] = [
                event.model_dump(mode="json")  # type: ignore[attr-defined]
                for event in events
            ]
        stdout.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        return
    for line in _record_lines(record, rationale):
        stdout.write(line + "\n")
    if events is not None:
        stdout.write("decision_trail:\n")
        for event in events:
            stdout.write(
                f"  - {event.occurred_at.isoformat()} "
                f"{event.action.value} by {event.actor} "
                f"({event.previous_status.value if event.previous_status else '-'} -> "
                f"{event.new_status.value})\n"
            )


def _split_symbol(symbol: str) -> tuple[str, str]:
    text = symbol.strip().upper()
    for separator in ("/", "-", "_"):
        if separator in text:
            base, _, quote = text.partition(separator)
            if base and quote:
                return base, quote
    for quote in sorted(_FIAT, key=len, reverse=True):
        if text.endswith(quote) and len(text) > len(quote):
            return text[: -len(quote)], quote
    return text, "USD"


def _demo_spec(
    symbol: str, venue: Venue, verified_at: datetime
) -> SymbolSpec:
    base, quote = _split_symbol(symbol)
    is_fx = base in _FIAT and quote in _FIAT
    if is_fx:
        contract_size = Decimal("100000")
        tick_size = Decimal("0.001") if quote == "JPY" else Decimal("0.0001")
        tick_value = tick_size * contract_size
        min_volume = Decimal("0.01")
        max_volume = Decimal("100")
        volume_step = Decimal("0.01")
    else:
        contract_size = Decimal("1")
        tick_size = Decimal("0.01")
        tick_value = tick_size
        min_volume = Decimal("0.0001")
        max_volume = Decimal("1000000")
        volume_step = Decimal("0.0001")
    return SymbolSpec(
        symbol=symbol.strip(),
        venue=venue,
        base_asset=base,
        quote_asset=quote,
        contract_size=contract_size,
        tick_size=tick_size,
        tick_value=tick_value,
        currency=quote,
        min_volume=min_volume,
        max_volume=max_volume,
        volume_step=volume_step,
        specs_verified_at=verified_at,
    )


def _default_venue(symbol: str) -> Venue:
    base, quote = _split_symbol(symbol)
    return Venue.OANDA if base in _FIAT and quote in _FIAT else Venue.CCXT


def _notifier(
    notifier: Optional[AlertDispatcher], stderr: TextIO
) -> AlertDispatcher:
    if notifier is not None:
        return notifier
    return AlertDispatcher([ConsoleChannel(stream=stderr)])


def _cmd_pending(
    service: TradeApprovalService,
    args: argparse.Namespace,
    *,
    stdout: TextIO,
) -> int:
    records = service.pending()
    if args.json:
        payload = [
            _record_dict(record, _rationale(service, record.proposal_id))
            for record in records
        ]
        stdout.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        return 0
    if not records:
        stdout.write("No pending approvals.\n")
        return 0
    stdout.write(f"{len(records)} pending approval(s).\n")
    for index, record in enumerate(records):
        if index:
            stdout.write("\n")
        for line in _record_lines(
            record, _rationale(service, record.proposal_id)
        ):
            stdout.write(line + "\n")
    return 0


def _cmd_show(
    service: TradeApprovalService,
    args: argparse.Namespace,
    *,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    try:
        record = service.require(args.proposal_id)
    except ApprovalNotFound as exc:
        stderr.write(f"error: {exc}\n")
        return 1
    _print_record(
        record,
        _rationale(service, record.proposal_id),
        stdout=stdout,
        as_json=args.json,
        events=service.store.events(record.proposal_id),
    )
    return 0


def _cmd_approve(
    service: TradeApprovalService,
    args: argparse.Namespace,
    *,
    stdout: TextIO,
    stderr: TextIO,
    now: datetime,
) -> int:
    actor = str(args.actor).strip()
    if not actor:
        stderr.write("error: approval requires a non-empty human actor\n")
        return 1
    try:
        record = service.require(args.proposal_id)
    except ApprovalNotFound as exc:
        stderr.write(f"error: {exc}\n")
        return 1
    if record.status is ApprovalStatus.APPROVED:
        stdout.write(
            f"already-decided: {record.proposal_id} is APPROVED\n"
        )
        return 0
    if record.status is ApprovalStatus.RISK_REJECTED:
        stderr.write(
            f"error: {record.proposal_id} was rejected by the risk engine "
            "and can never be approved\n"
        )
        return 1
    if record.status is ApprovalStatus.REJECTED:
        stderr.write(
            f"error: {record.proposal_id} was already rejected by a human\n"
        )
        return 1
    if record.status is ApprovalStatus.CANCELLED:
        stderr.write(f"error: {record.proposal_id} was cancelled\n")
        return 1
    try:
        updated = service.approve(
            args.proposal_id,
            actor=actor,
            occurred_at=now,
            reason=args.reason,
            human_authorized=True,
        )
    except RiskRejectedCannotBeApproved as exc:
        stderr.write(f"error: {exc}\n")
        return 1
    except ApprovalAlreadyDecided as exc:
        stderr.write(f"error: {exc}\n")
        return 1
    except (HumanApprovalRequired, ApprovalCancelled, ApprovalError) as exc:
        stderr.write(f"error: {exc}\n")
        return 1
    stdout.write(f"approved: {updated.proposal_id} by {updated.decided_by}\n")
    return 0


def _cmd_reject(
    service: TradeApprovalService,
    args: argparse.Namespace,
    *,
    stdout: TextIO,
    stderr: TextIO,
    now: datetime,
) -> int:
    actor = str(args.actor).strip()
    reason = str(args.reason).strip()
    if not actor:
        stderr.write("error: rejection requires a non-empty human actor\n")
        return 1
    if not reason:
        stderr.write("error: rejection requires a non-empty reason\n")
        return 1
    try:
        record = service.require(args.proposal_id)
    except ApprovalNotFound as exc:
        stderr.write(f"error: {exc}\n")
        return 1
    if record.status in (
        ApprovalStatus.REJECTED,
        ApprovalStatus.RISK_REJECTED,
    ):
        stdout.write(
            f"already-decided: {record.proposal_id} is {record.status.value}\n"
        )
        return 0
    if record.status is ApprovalStatus.APPROVED:
        stderr.write(
            f"error: {record.proposal_id} was already approved by a human\n"
        )
        return 1
    if record.status is ApprovalStatus.CANCELLED:
        stderr.write(f"error: {record.proposal_id} was cancelled\n")
        return 1
    try:
        updated = service.reject(
            args.proposal_id,
            actor=actor,
            occurred_at=now,
            reason=reason,
            human_authorized=True,
        )
    except (HumanApprovalRequired, ApprovalAlreadyDecided, ApprovalCancelled, ApprovalError) as exc:
        stderr.write(f"error: {exc}\n")
        return 1
    stdout.write(
        f"rejected: {updated.proposal_id} by {updated.decided_by} "
        f"({updated.decision_reason})\n"
    )
    return 0


def _cmd_propose(
    service: TradeApprovalService,
    args: argparse.Namespace,
    *,
    stdout: TextIO,
    stderr: TextIO,
    now: datetime,
) -> int:
    symbol = str(args.symbol).strip()
    side: Side = args.side
    entry: Decimal = args.entry
    stop_loss: Decimal = args.sl
    take_profit: Decimal = args.tp
    size: Decimal = args.size
    equity: Decimal = args.equity
    if not symbol:
        stderr.write("error: symbol must not be empty\n")
        return 1
    if size <= 0 or equity <= 0:
        stderr.write("error: size and equity must be > 0\n")
        return 1
    venue = args.venue or _default_venue(symbol)
    spec = _demo_spec(symbol, venue, now)
    assert spec.volume_step is not None and spec.min_volume is not None
    if size < spec.min_volume or size % spec.volume_step != 0:
        stderr.write(
            f"error: size must be >= {spec.min_volume} and a multiple of "
            f"{spec.volume_step}\n"
        )
        return 1
    risk_price = abs(entry - stop_loss)
    if risk_price <= 0:
        stderr.write("error: entry and stop loss must differ\n")
        return 1
    factor = spec.tick_value / spec.tick_size
    risk_per_lot = risk_price * factor
    target_risk = size * risk_per_lot
    # Derive the per-trade risk budget from the requested demo size. A tiny
    # buffer guarantees the risk engine floors back to exactly ``size``.
    risk_pct = target_risk / equity * Decimal("100")
    risk_pct = risk_pct * Decimal("1.0000001")
    if risk_pct <= 0 or risk_pct > Decimal("2"):
        stderr.write(
            "error: requested size implies more than 2% risk of the supplied "
            "equity; reduce --size or increase --equity\n"
        )
        return 1
    config = RiskConfig(risk_per_trade_pct=risk_pct)
    request = RiskRequest(
        symbol=symbol,
        venue=venue,
        side=side,
        entry_price=entry,
        stop_loss=stop_loss,
        take_profit=take_profit,
        spec=spec,
        equity=equity,
        balance=equity,
        free_margin=equity,
        open_positions=(),
        realized_pnl_today=Decimal("0"),
        realized_pnl_week=Decimal("0"),
        peak_equity=equity,
        recent_outcomes=(),
        session_time=now,
        market_data_time=now,
        data_complete=True,
        kill_switch=False,
        spread=Decimal("0"),
        commission_per_lot=Decimal("0"),
        slippage_per_side=Decimal("0"),
    )
    decision = evaluate(request, config)
    if not decision.approved:
        stderr.write(
            "error: sample proposal was REJECTED by the risk engine; "
            "nothing was queued for approval\n"
        )
        for reason in decision.reasons:
            stderr.write(f"  - {reason}\n")
        return 1
    if decision.final_volume != size:
        stderr.write(
            "error: risk engine sized "
            f"{decision.final_volume} instead of the requested {size}; "
            "nothing was queued\n"
        )
        return 1

    proposal_id = args.proposal_id or (
        f"SAMPLE:{symbol}:{side.value}:"
        f"{now.strftime('%Y%m%dT%H%M%SZ')}"
    )
    rationale = (
        str(args.reason),
    ) if args.reason else (
        f"Sample risk-approved proposal for {symbol} {side.value}",
        f"entry {entry} stop {stop_loss} target {take_profit} size {size}",
    )
    proposal = TradeProposal(
        proposal_id=proposal_id,
        symbol=symbol,
        venue=venue,
        side=side,
        setup_timeframe=Timeframe.M15,
        setup_id="sample",
        entry_price=entry,
        stop_loss=stop_loss,
        take_profit=take_profit,
        created_at=now,
        rationale=rationale,
        regime="SAMPLE",
    )
    record = record_trade_proposal(
        service,
        proposal,
        decision,
        mode=args.mode,
        occurred_at=now,
        submitted_by="approval-cli",
        data_reference=f"sample:{proposal_id}",
        strategy_version="sample-1.0",
        config_hash=decision.config_hash,
    )
    if record.status is ApprovalStatus.PENDING_APPROVAL:
        stdout.write(
            f"created: {record.proposal_id} is PENDING_APPROVAL "
            f"({record.symbol} {record.side.value}, size {record.volume}, "
            f"R {record.rr})\n"
        )
    else:
        stdout.write(
            f"existing: {record.proposal_id} is {record.status.value}\n"
        )
    return 0


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
    now_provider: Optional[Callable[[], datetime]] = None,
    notifier: Optional[AlertDispatcher] = None,
) -> int:
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    args = build_parser().parse_args(argv)
    db = _default_db_path(args.db)
    journal_db = _default_journal_db(args.journal_db, db)
    now = ensure_utc((now_provider or _now)())
    with ApprovalStore(db) as store, JournalStore(journal_db) as journal:
        service = TradeApprovalService(
            store, journal=journal, notifier=_notifier(notifier, err)
        )
        if args.command == "pending":
            return _cmd_pending(service, args, stdout=out)
        if args.command == "show":
            return _cmd_show(service, args, stdout=out, stderr=err)
        if args.command == "approve":
            return _cmd_approve(
                service, args, stdout=out, stderr=err, now=now
            )
        if args.command == "reject":
            return _cmd_reject(
                service, args, stdout=out, stderr=err, now=now
            )
        if args.command in ("propose", "sample"):
            return _cmd_propose(
                service, args, stdout=out, stderr=err, now=now
            )
    err.write(f"error: unknown command {args.command!r}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
