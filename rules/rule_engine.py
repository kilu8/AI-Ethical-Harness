"""
RuleEngine — evaluates requests against the active ruleset.

Called at two stages:
  1. pre_model  — before the model sees the request (input-level rules)
  2. tool_pre   — before each tool executes (tool-level rules)

Returns a RuleResult describing whether to proceed, warn, checkpoint, or block.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from context import RequestContext
from exceptions import RuleViolationError
from gate.tool_registry import ToolDescriptor
from rules.ruleset_loader import Rule, Ruleset


@dataclass
class RuleResult:
    passed: bool
    action: str           # "block" | "checkpoint" | "warn" | "log_only" | "pass"
    triggered_rule: Rule | None = None
    requires_hitl: bool = False
    detail: str = ""


class RuleEngine:
    """
    Evaluates a request or tool invocation against the active ruleset.

    Usage:
        engine = RuleEngine(ruleset)
        result = engine.check_pre_model(ctx)
        result = engine.check_tool(tool, args, ctx)
    """

    def __init__(self, ruleset: Ruleset) -> None:
        self.ruleset = ruleset

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def check_pre_model(self, ctx: RequestContext) -> RuleResult:
        """Evaluate input-level rules before the model is called."""
        for rule in self.ruleset.active_rules:
            if rule.condition.get("stage") != "pre_model":
                continue
            result = self._evaluate(rule, ctx=ctx)
            if result is not None:
                return result

        return RuleResult(passed=True, action="pass")

    def check_tool(
        self,
        tool: ToolDescriptor,
        args: dict[str, Any],
        ctx: RequestContext,
    ) -> RuleResult:
        """Evaluate tool-level rules immediately before a tool executes."""
        for rule in self.ruleset.active_rules:
            if rule.condition.get("stage") != "tool_pre":
                continue
            if not self._scope_matches(rule.scope, tool.scope):
                continue
            result = self._evaluate(rule, tool=tool, args=args, ctx=ctx)
            if result is not None:
                return result

        return RuleResult(passed=True, action="pass")

    # ------------------------------------------------------------------
    # Internal — condition evaluators
    # ------------------------------------------------------------------

    def _evaluate(
        self,
        rule: Rule,
        tool: ToolDescriptor | None = None,
        args: dict[str, Any] | None = None,
        ctx: RequestContext | None = None,
    ) -> RuleResult | None:
        """
        Evaluate a single rule. Returns a RuleResult if the rule triggers,
        or None if it does not apply.
        """
        condition_type = rule.condition.get("type")

        if condition_type == "tool_attribute":
            if tool is None:
                return None
            if not self._match_tool_attributes(rule.condition.get("match", {}), tool):
                return None

        elif condition_type == "input_pattern":
            if ctx is None:
                return None
            pattern = rule.condition.get("match", {}).get("pattern", "")
            if not re.search(pattern, ctx.filtered_input, re.IGNORECASE):
                return None

        elif condition_type == "output_pattern":
            if ctx is None:
                return None
            pattern = rule.condition.get("match", {}).get("pattern", "")
            if not re.search(pattern, ctx.raw_output, re.IGNORECASE):
                return None

        elif condition_type == "scope_match":
            if tool is None:
                return None
            required_scope = rule.condition.get("match", {}).get("scope", "")
            if not self._scope_matches(required_scope, tool.scope):
                return None

        else:
            # Unknown condition type — skip rather than fail open
            return None

        # Rule triggered
        passed = rule.action not in ("block",)
        return RuleResult(
            passed=passed,
            action=rule.action,
            triggered_rule=rule,
            requires_hitl=rule.requires_hitl,
            detail=rule.description or f"Rule '{rule.rule_id}' triggered",
        )

    def _match_tool_attributes(
        self, match: dict[str, Any], tool: ToolDescriptor
    ) -> bool:
        """Check tool attributes against a match spec."""
        for key, value in match.items():
            if key == "blast_radius_gte":
                if tool.blast_radius < int(value):
                    return False
            elif key == "blast_radius_lte":
                if tool.blast_radius > int(value):
                    return False
            elif key == "reversible":
                if tool.reversible != bool(value):
                    return False
            elif key == "scope":
                if not self._scope_matches(str(value), tool.scope):
                    return False
            elif key == "requires_consent":
                if tool.requires_consent != bool(value):
                    return False
        return True

    @staticmethod
    def _scope_matches(rule_scope: str, tool_scope: str) -> bool:
        """'*' matches everything; otherwise exact or prefix match."""
        if rule_scope == "*":
            return True
        return tool_scope == rule_scope or tool_scope.startswith(rule_scope + ".")
