"""Persistent de-duplication for analyst alerts.

A key is ``symbol + timeframe + setup id`` (the setup id already encodes the
originating BOS and order block). A key is suppressed while its setup is still
valid. Once the setup's ``valid_until`` has passed, the key may be reported
again only after the configured cooldown. State is a small JSON file under
``data/analyst_state`` so restarts do not re-send the same plan.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from aeigis.contracts.timestamps import ensure_utc, parse_iso_utc


def setup_key(symbol: str, timeframe: str, setup_id: str) -> str:
    """Stable de-duplication key for one structural setup."""
    return f"{symbol}|{timeframe}|{setup_id}"


@dataclass(frozen=True)
class SeenRecord:
    key: str
    first_seen: datetime
    last_sent: datetime
    valid_until: Optional[datetime]
    count: int

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "first_seen": self.first_seen.isoformat(),
            "last_sent": self.last_sent.isoformat(),
            "valid_until": (
                self.valid_until.isoformat() if self.valid_until else None
            ),
            "count": self.count,
        }


class DedupeStore:
    """JSON-backed, restart-safe seen-key store."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._records: dict[str, SeenRecord] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        records: dict[str, SeenRecord] = {}
        for key, value in (raw.get("records") or {}).items():
            try:
                records[key] = SeenRecord(
                    key=key,
                    first_seen=parse_iso_utc(value["first_seen"]),
                    last_sent=parse_iso_utc(value["last_sent"]),
                    valid_until=(
                        parse_iso_utc(value["valid_until"])
                        if value.get("valid_until")
                        else None
                    ),
                    count=int(value.get("count", 1)),
                )
            except (KeyError, TypeError, ValueError):
                continue
        self._records = records

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "records": {
                key: record.as_json()
                for key, record in sorted(self._records.items())
            },
        }
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        os.replace(temporary, self.path)

    def get(self, key: str) -> Optional[SeenRecord]:
        return self._records.get(key)

    def should_alert(
        self,
        key: str,
        *,
        now: datetime,
        valid_until: Optional[datetime],
        cooldown_seconds: int = 0,
    ) -> bool:
        """Return True only when this key has not already been delivered.

        While the setup is still valid the key is suppressed. After expiry the
        key may be re-alerted once the cooldown since the last send has passed.
        """
        moment = ensure_utc(now)
        record = self._records.get(key)
        if record is None:
            return True
        until = record.valid_until
        if until is not None and moment <= ensure_utc(until):
            return False
        if cooldown_seconds > 0:
            elapsed = moment - ensure_utc(record.last_sent)
            if elapsed < timedelta(seconds=int(cooldown_seconds)):
                return False
        return True

    def mark_sent(
        self,
        key: str,
        *,
        now: datetime,
        valid_until: Optional[datetime],
    ) -> SeenRecord:
        moment = ensure_utc(now)
        existing = self._records.get(key)
        record = SeenRecord(
            key=key,
            first_seen=existing.first_seen if existing else moment,
            last_sent=moment,
            valid_until=ensure_utc(valid_until) if valid_until else None,
            count=(existing.count + 1) if existing else 1,
        )
        self._records[key] = record
        self._save()
        return record

    def prune(self, *, before: datetime) -> int:
        """Drop records last sent before ``before``; return how many were removed."""
        cutoff = ensure_utc(before)
        stale = [
            key
            for key, record in self._records.items()
            if record.last_sent < cutoff
        ]
        for key in stale:
            self._records.pop(key, None)
        if stale:
            self._save()
        return len(stale)
