"""The audit chain.

Every material action is appended with the hash of the previous record, so
removing or editing any historical row breaks the chain and the nightly
integrity job notices. The canonical string built here MUST match the one in
fn_audit_chain() in db/schema.sql, otherwise the database and the application
would disagree about what was signed:

    prev_hash || '|' || event_type || '|' || entity_id || '|' ||
    occurred_at || '|' || detail

PostgreSQL renders timestamptz as '2026-10-18 09:15:00.123456+00'. The helper
below formats the same way, and tests/test_audit.py pins that format.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone

GENESIS_HASH = "0" * 64


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f+00")


def canonical_payload(prev_hash: str, event_type: str, entity_id: str | None,
                      occurred_at: datetime, detail_json: str | None) -> str:
    return "|".join([
        prev_hash,
        event_type,
        entity_id or "",
        _iso(occurred_at),
        detail_json or "",
    ])


def record_hash(prev_hash: str, event_type: str, entity_id: str | None,
                occurred_at: datetime, detail_json: str | None) -> str:
    return hashlib.sha256(
        canonical_payload(prev_hash, event_type, entity_id, occurred_at, detail_json).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class AuditEntry:
    sequence_no: int
    event_type: str
    entity_table: str
    entity_id: str | None
    occurred_at: datetime
    prev_hash: str
    record_hash: str
    detail_json: str | None = None


@dataclass
class AuditChain:
    """In-memory ledger. The PostgreSQL implementation uses the trigger."""

    entries: list[AuditEntry] = field(default_factory=list)

    @property
    def head(self) -> str:
        return self.entries[-1].record_hash if self.entries else GENESIS_HASH

    def append(self, event_type: str, entity_table: str, entity_id: str | None = None,
               occurred_at: datetime | None = None, detail_json: str | None = None) -> AuditEntry:
        when = occurred_at or datetime.now(timezone.utc)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        prev = self.head
        entry = AuditEntry(
            sequence_no=len(self.entries) + 1,
            event_type=event_type,
            entity_table=entity_table,
            entity_id=entity_id,
            occurred_at=when,
            prev_hash=prev,
            record_hash=record_hash(prev, event_type, entity_id, when, detail_json),
            detail_json=detail_json,
        )
        self.entries.append(entry)
        return entry

    def verify(self) -> tuple[bool, int | None]:
        """Return (intact, first_broken_sequence_no)."""
        prev = GENESIS_HASH
        for entry in self.entries:
            expected = record_hash(prev, entry.event_type, entry.entity_id,
                                   entry.occurred_at, entry.detail_json)
            if entry.prev_hash != prev or entry.record_hash != expected:
                return False, entry.sequence_no
            prev = entry.record_hash
        return True, None
