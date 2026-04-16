"""
RulesetLoader — loads, validates, and hash-stamps YAML rulesets at runtime.

Design Decision #3: Rules are YAML, not Python — with hash-chained versioning.

The checksum field in the YAML must match the SHA-256 of the rules array's
canonical JSON. This ensures the ruleset hasn't been quietly altered.

You can answer "which exact rules were active when this decision was made?"
entirely from the audit log, years later.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from exceptions import RulesetLoadError, RulesetTamperError


@dataclass
class Rule:
    rule_id: str
    version: str
    action: str              # "block" | "checkpoint" | "warn" | "log_only"
    condition: dict[str, Any]
    description: str = ""
    enabled: bool = True
    severity: int = 3        # 1–5
    scope: str = "*"
    requires_hitl: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Ruleset:
    version: str
    checksum: str
    rules: list[Rule]
    description: str = ""

    @property
    def active_rules(self) -> list[Rule]:
        return [r for r in self.rules if r.enabled]


class RulesetLoader:
    """
    Loads a YAML ruleset, validates its schema, and verifies its checksum.

    Usage:
        loader = RulesetLoader()
        ruleset = loader.load(Path("rulesets/default_v1.yaml"))
    """

    def load(self, path: Path, enforce_checksum: bool = True) -> Ruleset:
        if not path.exists():
            raise RulesetLoadError(str(path), "File not found")

        try:
            with path.open("r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise RulesetLoadError(str(path), f"YAML parse error: {e}") from e

        if not isinstance(data, dict):
            raise RulesetLoadError(str(path), "Ruleset must be a YAML mapping")

        for key in ("version", "checksum", "rules"):
            if key not in data:
                raise RulesetLoadError(str(path), f"Missing required key: '{key}'")

        if not isinstance(data["rules"], list):
            raise RulesetLoadError(str(path), "'rules' must be a list")

        if enforce_checksum:
            self._verify_checksum(data, path)

        rules = []
        for i, raw in enumerate(data["rules"]):
            try:
                rules.append(self._parse_rule(raw))
            except (KeyError, TypeError) as e:
                raise RulesetLoadError(str(path), f"Rule #{i} invalid: {e}") from e

        return Ruleset(
            version=str(data["version"]),
            checksum=str(data["checksum"]),
            rules=rules,
            description=data.get("description", ""),
        )

    @staticmethod
    def compute_checksum(rules_data: list[Any]) -> str:
        """Compute the expected checksum for a rules array."""
        canonical = json.dumps(rules_data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _verify_checksum(self, data: dict[str, Any], path: Path) -> None:
        expected = self.compute_checksum(data["rules"])
        if expected != data["checksum"]:
            raise RulesetTamperError(str(path))

    def _parse_rule(self, raw: dict[str, Any]) -> Rule:
        return Rule(
            rule_id=raw["rule_id"],
            version=str(raw["version"]),
            action=raw["action"],
            condition=raw["condition"],
            description=raw.get("description", ""),
            enabled=raw.get("enabled", True),
            severity=int(raw.get("severity", 3)),
            scope=raw.get("scope", "*"),
            requires_hitl=bool(raw.get("requires_hitl", False)),
            metadata=raw.get("metadata", {}),
        )
