"""
Typed audit event types — sealed enum.

Every event that can appear in the audit log is defined here.
Adding a new event type requires adding it here first.
"""

from enum import Enum


class AuditEventType(str, Enum):
    # Request lifecycle
    REQUEST_START = "request_start"
    REQUEST_COMPLETE = "request_complete"
    REQUEST_FAILED = "request_failed"

    # I/O filter
    INPUT_FILTERED = "input_filtered"
    INPUT_REJECTED = "input_rejected"
    OUTPUT_FILTERED = "output_filtered"
    OUTPUT_REJECTED = "output_rejected"

    # Consent
    SCOPES_RESOLVED = "scopes_resolved"
    CONSENT_GRANTED = "consent_granted"
    CONSENT_REVOKED = "consent_revoked"
    CONSENT_MISSING = "consent_missing"

    # Capability gate
    TOOLS_FILTERED = "tools_filtered"          # Model tool schema reduced to permitted set
    TOOL_GATE_APPROVED = "tool_gate_approved"  # Pre-execution second check passed
    TOOL_GATE_DENIED = "tool_gate_denied"      # Pre-execution second check failed

    # Rule engine
    RULE_CHECK_PRE = "rule_check_pre"          # Pre-model rule evaluation
    RULE_CHECK_TOOL = "rule_check_tool"        # Per-tool rule evaluation
    RULE_VIOLATED = "rule_violated"            # A rule blocked or checkpointed the request
    RULE_PASSED = "rule_passed"

    # Model adapter
    MODEL_CALLED = "model_called"
    MODEL_RESPONDED = "model_responded"
    MODEL_ERROR = "model_error"

    # Tool execution
    TOOL_INVOCATION_REQUESTED = "tool_invocation_requested"
    TOOL_EXECUTED = "tool_executed"
    TOOL_FAILED = "tool_failed"

    # Checkpoint (HITL)
    CHECKPOINT_TRIGGERED = "checkpoint_triggered"
    CHECKPOINT_APPROVED = "checkpoint_approved"
    CHECKPOINT_REJECTED = "checkpoint_rejected"
    CHECKPOINT_TIMEOUT = "checkpoint_timeout"
