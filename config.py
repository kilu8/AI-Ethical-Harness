"""
Runtime configuration for the ethical harness.

All thresholds, timeouts, and paths live here — never hardcoded in logic.
Load from environment variables or override at instantiation.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class HarnessConfig:
    # --- Ruleset ---
    ruleset_path: Path = field(
        default_factory=lambda: Path(__file__).parent / "rulesets" / "default_v1.yaml"
    )
    # Reject rulesets whose checksum doesn't match. Set False only in development.
    enforce_ruleset_checksum: bool = True

    # --- Audit log ---
    audit_log_path: Path = field(
        default_factory=lambda: Path(__file__).parent / "audit.log"
    )
    # Verify the full hash chain on startup. Expensive on large logs; disable for hot paths.
    verify_chain_on_startup: bool = True

    # --- Capability gate ---
    # Default blast_radius threshold above which a checkpoint is required.
    checkpoint_blast_radius_threshold: int = int(
        os.getenv("HARNESS_CHECKPOINT_BLAST_RADIUS", "7")
    )

    # --- Checkpoint ---
    # How long (seconds) to wait for a human decision before raising CheckpointTimeoutError.
    checkpoint_timeout_seconds: int = int(
        os.getenv("HARNESS_CHECKPOINT_TIMEOUT", "300")
    )

    # --- I/O filter ---
    # Maximum allowed input length in characters. 0 = unlimited.
    max_input_length: int = int(os.getenv("HARNESS_MAX_INPUT_LENGTH", "32000"))
    # Maximum allowed output length in characters. 0 = unlimited.
    max_output_length: int = int(os.getenv("HARNESS_MAX_OUTPUT_LENGTH", "32000"))

    # --- Consent ---
    # Default TTL for granted consents in seconds. 0 = session-scoped (no expiry).
    default_consent_ttl_seconds: int = int(
        os.getenv("HARNESS_CONSENT_TTL", "3600")
    )

    # --- Model adapter ---
    # Which provider to use when none is specified: "anthropic" | "openai" | "ollama"
    default_provider: str = os.getenv("HARNESS_DEFAULT_PROVIDER", "anthropic")
    # Model name passed to the adapter
    default_model: str = os.getenv("HARNESS_DEFAULT_MODEL", "claude-sonnet-4-6")

    @classmethod
    def from_env(cls) -> HarnessConfig:
        """Construct config from environment variables (all HARNESS_* prefixed)."""
        return cls()
