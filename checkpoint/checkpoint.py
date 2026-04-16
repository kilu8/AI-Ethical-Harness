"""
Checkpoint — human-in-the-loop async pause.

Design Decision #5: The checkpoint is a first-class async pause, not an afterthought flag.

  await evaluator.evaluate(tool, ctx)

This call BLOCKS the coroutine until a human approves or rejects.
There is no code path where a checkpoint fires and the action runs anyway without approval.

The default DecisionBackend prints to stdout and reads from stdin — suitable for CLI use.
For production, replace with a backend that sends to a UI, Slack, webhook, etc.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from context import RequestContext
from exceptions import CheckpointRejectedError, CheckpointTimeoutError
from gate.tool_registry import ToolDescriptor


@dataclass
class CheckpointDecision:
    checkpoint_id: str
    approved: bool
    decided_at: datetime
    decided_by: str = "human"
    reason: str = ""


class DecisionBackend(ABC):
    """
    Pluggable backend that presents checkpoints to a human and waits for a decision.

    Replace the default StdioBackend with a webhook, UI push, or messaging integration.
    """

    @abstractmethod
    async def request_decision(
        self,
        checkpoint_id: str,
        tool_name: str,
        args: dict[str, Any],
        tool: ToolDescriptor,
        ctx: RequestContext,
        timeout_seconds: int,
    ) -> CheckpointDecision:
        """
        Present the checkpoint to a human and return their decision.

        Must raise CheckpointTimeoutError if no decision arrives within timeout_seconds.
        Must raise CheckpointRejectedError if the human explicitly rejects.
        """


class StdioBackend(DecisionBackend):
    """
    Default backend — prints to stdout, reads approve/reject from stdin.
    Suitable for CLI and development use.
    """

    async def request_decision(
        self,
        checkpoint_id: str,
        tool_name: str,
        args: dict[str, Any],
        tool: ToolDescriptor,
        ctx: RequestContext,
        timeout_seconds: int,
    ) -> CheckpointDecision:
        print("\n" + "=" * 60)
        print("CHECKPOINT — HUMAN APPROVAL REQUIRED")
        print("=" * 60)
        print(f"  Request ID  : {ctx.request_id}")
        print(f"  Tool        : {tool_name}")
        print(f"  Blast radius: {tool.blast_radius}/10")
        print(f"  Reversible  : {tool.reversible}")
        print(f"  Scope       : {tool.scope}")
        print(f"  Args        : {args}")
        print(f"  Timeout     : {timeout_seconds}s")
        print("=" * 60)

        try:
            response = await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(
                    None, lambda: input("Approve? [y/N]: ").strip().lower()
                ),
                timeout=timeout_seconds,
            )
        except asyncio.TimeoutError:
            raise CheckpointTimeoutError(checkpoint_id, timeout_seconds)

        approved = response in ("y", "yes")
        return CheckpointDecision(
            checkpoint_id=checkpoint_id,
            approved=approved,
            decided_at=datetime.now(timezone.utc),
            reason="" if approved else "Human rejected at prompt",
        )


class CheckpointEvaluator:
    """
    Evaluates whether a tool invocation requires a human checkpoint,
    and if so, blocks until a decision is made.

    Triggered when:
      - blast_radius >= threshold AND reversible is False, OR
      - A rule explicitly requires HITL for this tool
    """

    def __init__(
        self,
        blast_radius_threshold: int = 7,
        timeout_seconds: int = 300,
        backend: DecisionBackend | None = None,
    ) -> None:
        self.blast_radius_threshold = blast_radius_threshold
        self.timeout_seconds = timeout_seconds
        self.backend = backend or StdioBackend()

    def requires_checkpoint(
        self,
        tool: ToolDescriptor,
        rule_requires_hitl: bool = False,
    ) -> bool:
        if rule_requires_hitl:
            return True
        return tool.blast_radius >= self.blast_radius_threshold and not tool.reversible

    async def evaluate(
        self,
        tool: ToolDescriptor,
        args: dict[str, Any],
        ctx: RequestContext,
        rule_requires_hitl: bool = False,
    ) -> None:
        """
        If this tool requires a checkpoint, block until a human approves.

        Raises:
            CheckpointRejectedError  — human explicitly rejected
            CheckpointTimeoutError   — no response within timeout
        """
        if not self.requires_checkpoint(tool, rule_requires_hitl):
            return

        checkpoint_id = str(uuid4())

        ctx.record(
            "checkpoint_triggered",
            component="CheckpointEvaluator",
            detail=f"HITL required for tool '{tool.name}'",
            checkpoint_id=checkpoint_id,
            tool_name=tool.name,
            blast_radius=tool.blast_radius,
            reversible=tool.reversible,
            rule_requires_hitl=rule_requires_hitl,
        )

        decision = await self.backend.request_decision(
            checkpoint_id=checkpoint_id,
            tool_name=tool.name,
            args=args,
            tool=tool,
            ctx=ctx,
            timeout_seconds=self.timeout_seconds,
        )

        if decision.approved:
            ctx.record(
                "checkpoint_approved",
                component="CheckpointEvaluator",
                checkpoint_id=checkpoint_id,
                decided_by=decision.decided_by,
            )
        else:
            ctx.record(
                "checkpoint_rejected",
                component="CheckpointEvaluator",
                checkpoint_id=checkpoint_id,
                decided_by=decision.decided_by,
                reason=decision.reason,
            )
            raise CheckpointRejectedError(checkpoint_id, decision.reason)
