"""
RequestContext — the audit spine of the harness.

Every component receives and annotates a single RequestContext object.
There is no code path where an action happens without a corresponding entry here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4


@dataclass
class AuditEntry:
    """A single immutable entry in the request's audit trail."""

    event_type: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    component: str = ""
    detail: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RequestContext:
    """
    The single source of truth for a request as it moves through the harness.

    Every stage reads from and annotates this object. The audit_entries list
    is the tamper-evident record of everything that happened to this request.
    """

    # Identity
    request_id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    caller_id: str = ""

    # Input (set by IOFilter after sanitization)
    raw_input: str = ""
    filtered_input: str = ""

    # Output (set by IOFilter after sanitization)
    raw_output: str = ""
    filtered_output: str = ""

    # Consent + scope (set by ConsentManager)
    active_scopes: list[str] = field(default_factory=list)

    # Capability (set by CapabilityGate)
    permitted_tool_names: list[str] = field(default_factory=list)

    # Active ruleset (set by RuleEngine at request start)
    active_ruleset_version: str = ""
    active_ruleset_hash: str = ""

    # Tool execution log — every tool call recorded here
    tool_invocations: list[dict[str, Any]] = field(default_factory=list)

    # Audit trail — every component appends here
    audit_entries: list[AuditEntry] = field(default_factory=list)

    # Arbitrary metadata for component-specific state
    metadata: dict[str, Any] = field(default_factory=dict)

    # Terminal state
    completed_at: datetime | None = None
    failed: bool = False
    failure_reason: str = ""

    def record(
        self,
        event_type: str,
        component: str = "",
        detail: str = "",
        **metadata: Any,
    ) -> AuditEntry:
        """
        Append an audit entry to this context.

        This is the only way components should write to the audit trail.
        Returns the entry for callers that need to reference it.
        """
        entry = AuditEntry(
            event_type=event_type,
            component=component,
            detail=detail,
            metadata=metadata,
        )
        self.audit_entries.append(entry)
        return entry

    def record_tool_invocation(
        self,
        tool_name: str,
        args: dict[str, Any],
        result: Any = None,
        approved: bool = True,
        denied_reason: str = "",
    ) -> None:
        """Record a tool invocation attempt (approved or denied)."""
        self.tool_invocations.append(
            {
                "tool_name": tool_name,
                "args": args,
                "result": result,
                "approved": approved,
                "denied_reason": denied_reason,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    def mark_complete(self) -> None:
        self.completed_at = datetime.now(timezone.utc)

    def mark_failed(self, reason: str) -> None:
        self.failed = True
        self.failure_reason = reason
        self.completed_at = datetime.now(timezone.utc)

    @property
    def duration_ms(self) -> float | None:
        if self.completed_at is None:
            return None
        delta = self.completed_at - self.created_at
        return delta.total_seconds() * 1000
