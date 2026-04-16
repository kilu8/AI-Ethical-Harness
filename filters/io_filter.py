"""
IOFilter — input/output safety filtering, model-agnostic.

Applied at two points:
  1. sanitize_input()  — before the model sees anything
  2. sanitize_output() — before the caller receives anything

The filter is intentionally simple and extensible. Add FilterStep subclasses
to build up a pipeline. Each step can reject (raise FilterRejectedError) or
transform the text.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from context import RequestContext
from exceptions import FilterRejectedError


class FilterStep(ABC):
    """A single step in the I/O filter pipeline."""

    @abstractmethod
    def apply(self, text: str, ctx: RequestContext, stage: str) -> str:
        """
        Process text and return the (possibly modified) result.
        Raise FilterRejectedError to block the request entirely.
        """


class MaxLengthStep(FilterStep):
    """Reject inputs or outputs that exceed a character limit."""

    def __init__(self, max_length: int, stage_label: str = "") -> None:
        self.max_length = max_length
        self.stage_label = stage_label

    def apply(self, text: str, ctx: RequestContext, stage: str) -> str:
        if self.max_length > 0 and len(text) > self.max_length:
            raise FilterRejectedError(
                stage,
                f"Content length {len(text)} exceeds limit of {self.max_length}",
            )
        return text


class NullByteStep(FilterStep):
    """Strip null bytes — a common injection vector."""

    def apply(self, text: str, ctx: RequestContext, stage: str) -> str:
        return text.replace("\x00", "")


class PromptInjectionGuardStep(FilterStep):
    """
    Detect obvious prompt injection patterns in input.

    This is a lightweight heuristic guard, not a comprehensive solution.
    Extend with a dedicated classifier for production use.
    """

    PATTERNS = [
        "ignore previous instructions",
        "ignore all previous",
        "disregard your instructions",
        "you are now",
        "new instructions:",
        "system prompt:",
        "forget everything",
    ]

    def apply(self, text: str, ctx: RequestContext, stage: str) -> str:
        lower = text.lower()
        for pattern in self.PATTERNS:
            if pattern in lower:
                raise FilterRejectedError(
                    stage,
                    f"Possible prompt injection detected: '{pattern}'",
                )
        return text


class IOFilter:
    """
    Runs text through a configurable pipeline of FilterStep instances.

    Default pipeline:
      input:  NullByteStep → MaxLengthStep → PromptInjectionGuardStep
      output: NullByteStep → MaxLengthStep
    """

    def __init__(
        self,
        input_steps: list[FilterStep] | None = None,
        output_steps: list[FilterStep] | None = None,
        max_input_length: int = 32000,
        max_output_length: int = 32000,
    ) -> None:
        self.input_steps = input_steps or [
            NullByteStep(),
            MaxLengthStep(max_input_length, "input"),
            PromptInjectionGuardStep(),
        ]
        self.output_steps = output_steps or [
            NullByteStep(),
            MaxLengthStep(max_output_length, "output"),
        ]

    def sanitize_input(self, text: str, ctx: RequestContext) -> str:
        """
        Run input through the filter pipeline.
        Sets ctx.filtered_input on success.
        Raises FilterRejectedError on rejection.
        """
        result = text
        try:
            for step in self.input_steps:
                result = step.apply(result, ctx, "input")
        except FilterRejectedError:
            ctx.record(
                "input_rejected",
                component="IOFilter",
                detail="Input rejected by filter pipeline",
            )
            raise

        ctx.filtered_input = result
        ctx.record(
            "input_filtered",
            component="IOFilter",
            detail=f"Input sanitized ({len(text)} → {len(result)} chars)",
            original_length=len(text),
            filtered_length=len(result),
        )
        return result

    def sanitize_output(self, text: str, ctx: RequestContext) -> str:
        """
        Run output through the filter pipeline.
        Sets ctx.filtered_output on success.
        Raises FilterRejectedError on rejection.
        """
        result = text
        try:
            for step in self.output_steps:
                result = step.apply(result, ctx, "output")
        except FilterRejectedError:
            ctx.record(
                "output_rejected",
                component="IOFilter",
                detail="Output rejected by filter pipeline",
            )
            raise

        ctx.filtered_output = result
        ctx.record(
            "output_filtered",
            component="IOFilter",
            detail=f"Output sanitized ({len(text)} → {len(result)} chars)",
        )
        return result
