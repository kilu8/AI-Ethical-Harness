"""
HarnessOrchestrator — entry point, owns the full request lifecycle.

This is the only class callers interact with directly.
Every other component is internal to the harness.

Full request flow:
  1. IOFilter.sanitize_input()
  2. ConsentManager.resolve_scopes()
  3. CapabilityGate.filter_tools()
  4. RuleEngine.check_pre_model()
  5. ModelAdapter.complete()  [tool loop]
     a. CapabilityGate.check_invocation()   ← TOCTOU second check
     b. CheckpointEvaluator.evaluate()      ← HITL if required
     c. tool.run()
     d. AuditLog.append()
  6. IOFilter.sanitize_output()
  7. Return filtered response
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Awaitable

from adapters.base import ModelAdapter, ModelMessage, ModelResponse, ToolSchema
from audit.audit_log import AuditLog
from checkpoint.checkpoint import CheckpointEvaluator, DecisionBackend
from config import HarnessConfig
from consent.consent_manager import ConsentManager
from context import RequestContext
from exceptions import FilterRejectedError, HarnessError, RuleViolationError
from filters.io_filter import IOFilter
from gate.capability_gate import CapabilityGate
from gate.tool_registry import ToolRegistry
from rules.rule_engine import RuleEngine
from rules.ruleset_loader import RulesetLoader


# A tool implementation: async callable that receives args + context, returns any
ToolFn = Callable[[dict[str, Any], RequestContext], Awaitable[Any]]


class HarnessOrchestrator:
    """
    The harness entry point.

    Usage:
        harness = HarnessOrchestrator(
            adapter=AnthropicAdapter(),
            registry=registry,
            consent=consent_manager,
        )
        harness.register_tool("read_file", read_file_fn)
        response = await harness.run(caller_id="user-1", user_input="...")
    """

    def __init__(
        self,
        adapter: ModelAdapter,
        registry: ToolRegistry,
        consent: ConsentManager,
        config: HarnessConfig | None = None,
        checkpoint_backend: DecisionBackend | None = None,
    ) -> None:
        self.config = config or HarnessConfig()
        self.adapter = adapter
        self.registry = registry
        self.consent = consent

        # Load ruleset
        loader = RulesetLoader()
        self.ruleset = loader.load(
            self.config.ruleset_path,
            enforce_checksum=self.config.enforce_ruleset_checksum,
        )

        # Build components
        self.io_filter = IOFilter(
            max_input_length=self.config.max_input_length,
            max_output_length=self.config.max_output_length,
        )
        self.gate = CapabilityGate(registry)
        self.rule_engine = RuleEngine(self.ruleset)
        self.checkpoint = CheckpointEvaluator(
            blast_radius_threshold=self.config.checkpoint_blast_radius_threshold,
            timeout_seconds=self.config.checkpoint_timeout_seconds,
            backend=checkpoint_backend,
        )
        self.audit = AuditLog(
            path=self.config.audit_log_path,
            verify_on_load=self.config.verify_chain_on_startup,
        )

        # Registered tool implementations
        self._tool_fns: dict[str, ToolFn] = {}

    def register_tool(self, name: str, fn: ToolFn) -> None:
        """Register an async callable as the implementation for a tool."""
        if name not in self.registry:
            raise KeyError(f"Tool '{name}' is not in the registry. Register it there first.")
        self._tool_fns[name] = fn

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    async def run(
        self,
        caller_id: str,
        user_input: str,
        system_prompt: str = "",
        conversation_history: list[ModelMessage] | None = None,
        max_turns: int = 10,
    ) -> str:
        """
        Run a full request through the harness.

        Returns the final filtered text response.
        Raises HarnessError subclasses on policy violations.
        """
        ctx = RequestContext(caller_id=caller_id, raw_input=user_input)

        self._audit_event(ctx, "request_start", "HarnessOrchestrator",
                          f"Request from caller '{caller_id}'")

        try:
            return await self._run_request(ctx, user_input, system_prompt,
                                           conversation_history or [], max_turns)
        except HarnessError:
            ctx.mark_failed("HarnessError")
            self._audit_event(ctx, "request_failed", "HarnessOrchestrator",
                              ctx.failure_reason)
            raise
        except Exception as e:
            ctx.mark_failed(str(e))
            self._audit_event(ctx, "request_failed", "HarnessOrchestrator", str(e))
            raise

    # ------------------------------------------------------------------
    # Internal pipeline
    # ------------------------------------------------------------------

    async def _run_request(
        self,
        ctx: RequestContext,
        user_input: str,
        system_prompt: str,
        history: list[ModelMessage],
        max_turns: int,
    ) -> str:
        # 1. Filter input
        filtered_input = self.io_filter.sanitize_input(user_input, ctx)

        # 2. Resolve consent scopes
        ctx.active_scopes = self.consent.resolve_scopes(ctx.caller_id)
        ctx.record("scopes_resolved", component="ConsentManager",
                   detail=f"Active scopes: {ctx.active_scopes}",
                   scopes=ctx.active_scopes)

        # 3. Filter tools to permitted set
        permitted_tools = self.gate.filter_tools(ctx)
        tool_schemas = [
            ToolSchema(
                name=t.name,
                description=t.description,
                parameters=t.parameters,
            )
            for t in permitted_tools
        ]

        # 4. Pre-model rule check
        pre_result = self.rule_engine.check_pre_model(ctx)
        ctx.record("rule_check_pre", component="RuleEngine",
                   detail=pre_result.detail, action=pre_result.action)
        if not pre_result.passed:
            raise RuleViolationError(
                pre_result.triggered_rule.rule_id if pre_result.triggered_rule else "unknown",
                pre_result.detail,
            )

        # Set ruleset metadata on context
        ctx.active_ruleset_version = self.ruleset.version
        ctx.active_ruleset_hash = self.ruleset.checksum

        # 5. Model + tool loop
        messages = list(history) + [ModelMessage(role="user", content=filtered_input)]
        final_text = ""

        for turn in range(max_turns):
            ctx.record("model_called", component="ModelAdapter",
                       detail=f"Turn {turn + 1}/{max_turns}",
                       provider=self.adapter.provider_name)

            response: ModelResponse = await self.adapter.complete(
                messages=messages,
                tools=tool_schemas,
                model=self.config.default_model,
                system_prompt=system_prompt,
            )

            ctx.record("model_responded", component="ModelAdapter",
                       stop_reason=response.stop_reason,
                       input_tokens=response.input_tokens,
                       output_tokens=response.output_tokens)

            if response.content:
                final_text = response.content

            # No tool calls — we're done
            if not response.tool_calls:
                break

            # Execute each tool call through the gate + checkpoint
            tool_results = []
            for call in response.tool_calls:
                result = await self._execute_tool(call.tool_name, call.args, ctx)
                tool_results.append({
                    "tool_use_id": call.call_id,
                    "content": str(result),
                })

            # Append assistant turn + tool results to history
            messages.append(ModelMessage(role="assistant", content=response.content or ""))
            messages.append(ModelMessage(
                role="user",
                content=str(tool_results),  # Simplified; adapters can normalize
            ))

        # 6. Filter output
        filtered_output = self.io_filter.sanitize_output(final_text, ctx)
        ctx.mark_complete()
        self._audit_event(ctx, "request_complete", "HarnessOrchestrator",
                          f"Completed in {ctx.duration_ms:.0f}ms")
        return filtered_output

    async def _execute_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        ctx: RequestContext,
    ) -> Any:
        ctx.record("tool_invocation_requested", component="HarnessOrchestrator",
                   tool_name=tool_name, args=args)

        # Gate check #2 — TOCTOU close
        tool = self.gate.check_invocation(tool_name, ctx)

        # Rule check for this tool
        rule_result = self.rule_engine.check_tool(tool, args, ctx)
        ctx.record("rule_check_tool", component="RuleEngine",
                   tool_name=tool_name, action=rule_result.action,
                   detail=rule_result.detail)

        if not rule_result.passed:
            ctx.record_tool_invocation(tool_name, args, approved=False,
                                       denied_reason=rule_result.detail)
            raise RuleViolationError(
                rule_result.triggered_rule.rule_id if rule_result.triggered_rule else "unknown",
                rule_result.detail,
            )

        # Checkpoint if required
        await self.checkpoint.evaluate(
            tool=tool,
            args=args,
            ctx=ctx,
            rule_requires_hitl=rule_result.requires_hitl,
        )

        # Execute
        fn = self._tool_fns.get(tool_name)
        if fn is None:
            raise HarnessError(f"No implementation registered for tool '{tool_name}'")

        result = await fn(args, ctx)

        ctx.record_tool_invocation(tool_name, args, result=result, approved=True)
        ctx.record("tool_executed", component="HarnessOrchestrator",
                   tool_name=tool_name)
        self._audit_event(ctx, "tool_executed", "HarnessOrchestrator",
                          f"Tool '{tool_name}' executed")
        return result

    def _audit_event(
        self,
        ctx: RequestContext,
        event_type: str,
        component: str,
        detail: str,
        **metadata: Any,
    ) -> None:
        self.audit.append(
            request_id=ctx.request_id,
            event_type=event_type,
            component=component,
            detail=detail,
            ruleset_version=ctx.active_ruleset_version,
            ruleset_hash=ctx.active_ruleset_hash,
            **metadata,
        )
