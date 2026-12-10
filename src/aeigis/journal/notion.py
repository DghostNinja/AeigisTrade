"""Notion sync interface and non-blocking stub (Phase 9, P0-6; spec §10).

Notion is optional. This module defines the interface only; it contains no
credentials and performs no network calls. The journal writer catches every
adapter exception so a missing or broken Notion integration can never block
local journaling or trading.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Protocol, runtime_checkable

from aeigis.journal.models import JournalEntry


class NotionSyncStatus(str, Enum):
    SYNCED = "SYNCED"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class NotionSyncResult:
    status: NotionSyncStatus
    detail: str = ""
    external_id: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.status is NotionSyncStatus.SYNCED


@runtime_checkable
class NotionAdapter(Protocol):
    @property
    def enabled(self) -> bool: ...

    def sync(self, entry: JournalEntry) -> NotionSyncResult: ...


class NullNotionAdapter:
    """Default adapter: disabled, no credentials, no network, never blocks."""

    @property
    def enabled(self) -> bool:
        return False

    def sync(self, entry: JournalEntry) -> NotionSyncResult:
        return NotionSyncResult(
            status=NotionSyncStatus.SKIPPED,
            detail="Notion integration is not configured",
        )


class StubNotionAdapter(NullNotionAdapter):
    """Explicit stub alias for tests/deployments that have no Notion workspace."""
