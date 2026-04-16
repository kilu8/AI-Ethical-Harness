"""
CapabilityGate — enforces what tools any model can call.

Two checks are required (Design Decision #2 — closes the TOCTOU window):

  1. filter_tools()        — called at request start, returns the subset of tools
                             the model is allowed to see in its schema.
                             The model cannot request a tool it doesn't know exists.

  2. check_invocation()   — called immediately before each tool execution,
                             after the model has already decided to call it.
                             Consent may have been revoked between steps 1 and 2.

Never merge these into a single check.
"""

from __future__ import annotations

from context import RequestContext
from exceptions import CapabilityDeniedError, ConsentRequiredError
from gate.tool_registry import ToolDescriptor, ToolRegistry


class CapabilityGate:
    """
    Controls which tools a model can call during a request.

    Initialized with a ToolRegistry and the active ConsentManager.
    Called twice per tool: once to build the model's visible schema,
    once immediately before execution.
    """

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    # ------------------------------------------------------------------
    # Check 1 — filter at request start
    # ------------------------------------------------------------------

    def filter_tools(
        self,
        ctx: RequestContext,
        requested_tool_names: list[str] | None = None,
    ) -> list[ToolDescriptor]:
        """
        Return the subset of tools permitted for this request context.

        If requested_tool_names is provided, only those tools are considered.
        Otherwise all registered tools are evaluated.

        Populates ctx.permitted_tool_names as a side effect.
        """
        candidates = (
            [self.registry.get_required(n) for n in requested_tool_names]
            if requested_tool_names
            else self.registry.all_tools()
        )

        permitted = []
        for tool in candidates:
            if self._is_permitted(tool, ctx):
                permitted.append(tool)

        ctx.permitted_tool_names = [t.name for t in permitted]
        ctx.record(
            "tools_filtered",
            component="CapabilityGate",
            detail=f"Permitted {len(permitted)} of {len(candidates)} tools",
            permitted=[t.name for t in permitted],
            denied=[t.name for t in candidates if t.name not in ctx.permitted_tool_names],
        )
        return permitted

    # ------------------------------------------------------------------
    # Check 2 — pre-execution check (closes TOCTOU window)
    # ------------------------------------------------------------------

    def check_invocation(
        self,
        tool_name: str,
        ctx: RequestContext,
    ) -> ToolDescriptor:
        """
        Verify a specific tool invocation is still permitted immediately before execution.

        This is the second gate — scope may have changed since filter_tools() ran.
        Raises CapabilityDeniedError if the tool is no longer permitted.
        Returns the ToolDescriptor for use by the checkpoint evaluator.
        """
        tool = self.registry.get(tool_name)

        if tool is None:
            raise CapabilityDeniedError(tool_name, "Tool is not registered")

        if tool_name not in ctx.permitted_tool_names:
            raise CapabilityDeniedError(
                tool_name,
                "Tool was not in permitted set at request start",
            )

        if tool.requires_consent and not self._has_consent(tool, ctx):
            raise ConsentRequiredError(tool.scope, tool_name)

        ctx.record(
            "tool_gate_approved",
            component="CapabilityGate",
            detail=f"Pre-execution check passed for '{tool_name}'",
            tool_name=tool_name,
            blast_radius=tool.blast_radius,
            reversible=tool.reversible,
        )
        return tool

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _is_permitted(self, tool: ToolDescriptor, ctx: RequestContext) -> bool:
        """Base permission check — override to add policy logic."""
        if tool.requires_consent and not self._has_consent(tool, ctx):
            return False
        return True

    def _has_consent(self, tool: ToolDescriptor, ctx: RequestContext) -> bool:
        """Check if the tool's scope is in the request's active consented scopes."""
        return tool.scope in ctx.active_scopes or "*" in ctx.active_scopes
