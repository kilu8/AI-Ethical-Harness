"""
ConsentManager — who approved what scope, time-bounded, revocable.

Consent is granted per (caller_id, scope) pair with an optional TTL.
The capability gate checks active consents before permitting tool calls.

Scopes are dot-separated namespaces, e.g.:
  "filesystem"          — any filesystem access
  "filesystem.read"     — read-only filesystem
  "network"             — any network access
  "shell"               — shell execution
  "*"                   — all scopes (superuser — use carefully)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any


@dataclass
class ConsentGrant:
    caller_id: str
    scope: str
    granted_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime | None = None   # None = session-scoped (no expiry)
    granted_by: str = "user"             # Who authorized this grant
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.expires_at

    @property
    def is_active(self) -> bool:
        return not self.is_expired


class ConsentManager:
    """
    Manages consent grants for callers.

    Grants are stored in memory (session-scoped by default).
    For persistent consent across sessions, subclass and override _load/_save.
    """

    def __init__(self, default_ttl_seconds: int = 3600) -> None:
        self.default_ttl_seconds = default_ttl_seconds
        # (caller_id, scope) -> ConsentGrant
        self._grants: dict[tuple[str, str], ConsentGrant] = {}

    # ------------------------------------------------------------------
    # Granting and revoking
    # ------------------------------------------------------------------

    def grant(
        self,
        caller_id: str,
        scope: str,
        ttl_seconds: int | None = None,
        granted_by: str = "user",
        **metadata: Any,
    ) -> ConsentGrant:
        """
        Grant consent for a caller to access a scope.

        ttl_seconds=0 means session-scoped (no expiry).
        ttl_seconds=None uses the manager's default TTL.
        """
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds
        expires_at = (
            datetime.now(timezone.utc) + timedelta(seconds=ttl) if ttl > 0 else None
        )

        grant = ConsentGrant(
            caller_id=caller_id,
            scope=scope,
            expires_at=expires_at,
            granted_by=granted_by,
            metadata=metadata,
        )
        self._grants[(caller_id, scope)] = grant
        return grant

    def revoke(self, caller_id: str, scope: str) -> bool:
        """Revoke a specific consent grant. Returns True if it existed."""
        key = (caller_id, scope)
        if key in self._grants:
            del self._grants[key]
            return True
        return False

    def revoke_all(self, caller_id: str) -> int:
        """Revoke all consents for a caller. Returns count revoked."""
        keys = [k for k in self._grants if k[0] == caller_id]
        for k in keys:
            del self._grants[k]
        return len(keys)

    # ------------------------------------------------------------------
    # Checking
    # ------------------------------------------------------------------

    def has_consent(self, caller_id: str, scope: str) -> bool:
        """
        Check if a caller has active consent for a scope.

        Checks exact scope match, wildcard (*), and parent scopes.
        e.g. caller with "filesystem" consent satisfies "filesystem.read".
        """
        # Wildcard
        if self._is_active(caller_id, "*"):
            return True
        # Exact match
        if self._is_active(caller_id, scope):
            return True
        # Parent scope match (filesystem satisfies filesystem.read)
        parts = scope.split(".")
        for i in range(len(parts) - 1, 0, -1):
            parent = ".".join(parts[:i])
            if self._is_active(caller_id, parent):
                return True
        return False

    def active_scopes(self, caller_id: str) -> list[str]:
        """Return all currently active scopes for a caller."""
        return [
            scope
            for (cid, scope), grant in self._grants.items()
            if cid == caller_id and grant.is_active
        ]

    def resolve_scopes(self, caller_id: str) -> list[str]:
        """
        Resolve and return active scopes for a caller.
        Prunes expired grants as a side effect.
        """
        self._prune_expired()
        return self.active_scopes(caller_id)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _is_active(self, caller_id: str, scope: str) -> bool:
        grant = self._grants.get((caller_id, scope))
        return grant is not None and grant.is_active

    def _prune_expired(self) -> None:
        expired = [k for k, g in self._grants.items() if g.is_expired]
        for k in expired:
            del self._grants[k]
