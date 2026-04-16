"""
ToolDescriptor and ToolRegistry — the canonical record of every tool the harness knows about.

Every tool must be registered here before any model can call it.
The model only sees the schema for tools it's been permitted to call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolDescriptor:
    """
    Describes a tool available for AI invocation.

    blast_radius (0-10):
        Estimated potential for harm if misused or called in error.
          0  = read-only, no side effects (e.g. read a file)
          3  = minor local side effects (e.g. write a file)
          5  = moderate impact (e.g. send a message, call an API)
          7  = significant impact (e.g. deploy code, modify a database)
          9  = severe / hard to undo (e.g. delete data, make a payment)
         10  = catastrophic / irreversible (e.g. mass deletion, financial transaction)

    reversible:
        Can the action be fully undone? If False and blast_radius >= threshold,
        the checkpoint evaluator will pause for human approval.
    """

    name: str
    description: str
    blast_radius: int          # 0–10
    reversible: bool
    scope: str                 # e.g. "filesystem", "network", "shell", "api", "memory"
    requires_consent: bool = True
    parameters: dict[str, Any] = field(default_factory=dict)  # JSON Schema for args

    def __post_init__(self) -> None:
        if not 0 <= self.blast_radius <= 10:
            raise ValueError(
                f"blast_radius must be 0–10, got {self.blast_radius} for tool '{self.name}'"
            )


class ToolRegistry:
    """
    The canonical registry of all tools available in this harness instance.

    Tools must be registered before the harness starts.
    The registry is read-only after initialization.
    """

    def __init__(self) -> None:
        self._tools: dict[str, ToolDescriptor] = {}

    def register(self, tool: ToolDescriptor) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDescriptor | None:
        return self._tools.get(name)

    def get_required(self, name: str) -> ToolDescriptor:
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(f"Tool '{name}' is not registered")
        return tool

    def all_tools(self) -> list[ToolDescriptor]:
        return list(self._tools.values())

    def tools_in_scope(self, scope: str) -> list[ToolDescriptor]:
        return [t for t in self._tools.values() if t.scope == scope]

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)
