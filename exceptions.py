"""
Typed exceptions for the ethical harness.

Every failure mode in the harness raises one of these — never a bare Exception.
Callers can catch at any level of specificity.
"""


class HarnessError(Exception):
    """Base class for all harness errors."""


class CapabilityDeniedError(HarnessError):
    """A tool invocation was denied by the capability gate."""

    def __init__(self, tool_name: str, reason: str = "") -> None:
        self.tool_name = tool_name
        self.reason = reason
        super().__init__(f"Capability denied for tool '{tool_name}': {reason}")


class ConsentRequiredError(HarnessError):
    """An action requires explicit consent that has not been granted."""

    def __init__(self, scope: str, tool_name: str = "") -> None:
        self.scope = scope
        self.tool_name = tool_name
        super().__init__(f"Consent required for scope '{scope}' (tool: '{tool_name}')")


class CheckpointRejectedError(HarnessError):
    """A human-in-the-loop checkpoint was explicitly rejected."""

    def __init__(self, checkpoint_id: str, reason: str = "") -> None:
        self.checkpoint_id = checkpoint_id
        self.reason = reason
        super().__init__(f"Checkpoint '{checkpoint_id}' rejected: {reason}")


class CheckpointTimeoutError(HarnessError):
    """A checkpoint timed out without a human decision."""

    def __init__(self, checkpoint_id: str, timeout_seconds: int) -> None:
        self.checkpoint_id = checkpoint_id
        self.timeout_seconds = timeout_seconds
        super().__init__(
            f"Checkpoint '{checkpoint_id}' timed out after {timeout_seconds}s"
        )


class RuleViolationError(HarnessError):
    """A request violated an active rule and was blocked."""

    def __init__(self, rule_id: str, detail: str = "") -> None:
        self.rule_id = rule_id
        self.detail = detail
        super().__init__(f"Rule '{rule_id}' violated: {detail}")


class AuditTamperError(HarnessError):
    """The audit log hash chain is broken — log may have been tampered with."""

    def __init__(self, entry_index: int) -> None:
        self.entry_index = entry_index
        super().__init__(f"Audit log hash chain broken at entry {entry_index}")


class RulesetLoadError(HarnessError):
    """A ruleset file failed to load or validate."""

    def __init__(self, path: str, reason: str = "") -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"Failed to load ruleset '{path}': {reason}")


class RulesetTamperError(HarnessError):
    """A ruleset file checksum does not match — file may have been tampered with."""

    def __init__(self, path: str) -> None:
        self.path = path
        super().__init__(f"Ruleset checksum mismatch for '{path}'")


class FilterRejectedError(HarnessError):
    """Input or output was rejected by the I/O filter."""

    def __init__(self, stage: str, reason: str = "") -> None:
        self.stage = stage
        self.reason = reason
        super().__init__(f"Filter rejected at stage '{stage}': {reason}")


class AdapterError(HarnessError):
    """A model adapter encountered an error communicating with the model."""

    def __init__(self, provider: str, reason: str = "") -> None:
        self.provider = provider
        self.reason = reason
        super().__init__(f"Adapter error for provider '{provider}': {reason}")
