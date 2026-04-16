"""
AuditLog — append-only, hash-chained, tamper-evident log.

Each entry contains a SHA-256 hash of the previous entry's content,
forming a chain. Any modification to a past entry breaks all subsequent hashes.

The log is written to a JSONL file (one JSON object per line).
On startup, call verify_chain() to confirm integrity.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from exceptions import AuditTamperError


@dataclass
class LogEntry:
    index: int
    request_id: str
    event_type: str
    component: str
    detail: str
    timestamp: str
    ruleset_version: str
    ruleset_hash: str
    metadata: dict[str, Any]
    prev_hash: str       # SHA-256 of the previous entry's canonical JSON
    entry_hash: str = "" # SHA-256 of this entry (set after construction)

    def canonical_json(self) -> str:
        """Deterministic JSON for hashing — excludes entry_hash itself."""
        d = asdict(self)
        d.pop("entry_hash", None)
        return json.dumps(d, sort_keys=True, separators=(",", ":"))

    def compute_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()


class AuditLog:
    """
    Append-only, hash-chained audit log.

    Usage:
        log = AuditLog(path=Path("audit.log"))
        log.append(request_id, event_type, component, detail, ruleset_version, ruleset_hash)
        log.verify_chain()  # raises AuditTamperError if broken
    """

    GENESIS_HASH = "0" * 64  # Sentinel hash for the first entry

    def __init__(self, path: Path, verify_on_load: bool = True) -> None:
        self.path = path
        self._entries: list[LogEntry] = []

        if path.exists():
            self._load()
            if verify_on_load:
                self.verify_chain()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def append(
        self,
        request_id: UUID | str,
        event_type: str,
        component: str = "",
        detail: str = "",
        ruleset_version: str = "",
        ruleset_hash: str = "",
        **metadata: Any,
    ) -> LogEntry:
        prev_hash = self._entries[-1].entry_hash if self._entries else self.GENESIS_HASH

        entry = LogEntry(
            index=len(self._entries),
            request_id=str(request_id),
            event_type=event_type,
            component=component,
            detail=detail,
            timestamp=datetime.now(timezone.utc).isoformat(),
            ruleset_version=ruleset_version,
            ruleset_hash=ruleset_hash,
            metadata=metadata,
            prev_hash=prev_hash,
        )
        entry.entry_hash = entry.compute_hash()

        self._entries.append(entry)
        self._write_entry(entry)
        return entry

    def verify_chain(self) -> None:
        """
        Walk the entire chain and verify every hash links correctly.
        Raises AuditTamperError at the first broken link.
        """
        expected_prev = self.GENESIS_HASH

        for entry in self._entries:
            if entry.prev_hash != expected_prev:
                raise AuditTamperError(entry.index)

            recomputed = entry.compute_hash()
            if recomputed != entry.entry_hash:
                raise AuditTamperError(entry.index)

            expected_prev = entry.entry_hash

    def entries_for_request(self, request_id: UUID | str) -> list[LogEntry]:
        rid = str(request_id)
        return [e for e in self._entries if e.request_id == rid]

    def __len__(self) -> int:
        return len(self._entries)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _load(self) -> None:
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                data = json.loads(line)
                self._entries.append(LogEntry(**data))

    def _write_entry(self, entry: LogEntry) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(entry), separators=(",", ":")) + "\n")
