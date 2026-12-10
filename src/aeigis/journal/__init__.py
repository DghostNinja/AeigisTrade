"""Journal and audit trail (Phase 9, P0-6; PROJECT_SPEC §10).

SQLite is the source of truth. Notion is an optional, non-blocking interface.
"""
from aeigis.journal.models import (
    AuditEntry,
    AuditRecord,
    JournalDecision,
    JournalEntry,
)
from aeigis.journal.notion import (
    NotionAdapter,
    NotionSyncResult,
    NotionSyncStatus,
    NullNotionAdapter,
    StubNotionAdapter,
)
from aeigis.journal.store import (
    GENESIS_HASH,
    AuditTamperedError,
    JournalError,
    JournalStore,
)
from aeigis.journal.writer import JournalWriter

__all__ = [
    "AuditEntry",
    "AuditRecord",
    "AuditTamperedError",
    "GENESIS_HASH",
    "JournalDecision",
    "JournalEntry",
    "JournalError",
    "JournalStore",
    "JournalWriter",
    "NotionAdapter",
    "NotionSyncResult",
    "NotionSyncStatus",
    "NullNotionAdapter",
    "StubNotionAdapter",
]
