"""
ModelAdapter ABC — the only surface models touch.

The adapter receives:
  - Pre-filtered, sanitized input
  - Pre-scoped tool schemas (only what consent + capability gate allow)

The model cannot:
  - See raw user data
  - Touch the consent store
  - Read or write the audit log
  - Know what rules are active

Ethics are owned by the harness. The adapter is a dumb pipe to the model.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolSchema:
    """Normalized tool schema passed to the model."""
    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass
class ModelMessage:
    """A single message in the conversation."""
    role: str   # "user" | "assistant" | "system"
    content: str


@dataclass
class ToolCall:
    """A tool invocation requested by the model."""
    tool_name: str
    args: dict[str, Any]
    call_id: str = ""


@dataclass
class ModelResponse:
    """Normalized response from any model provider."""
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = ""          # "end_turn" | "tool_use" | "max_tokens"
    input_tokens: int = 0
    output_tokens: int = 0
    raw: Any = None                # The raw provider response, for debugging


class ModelAdapter(ABC):
    """
    Abstract base class for all model provider adapters.

    Subclasses implement complete() for their specific provider SDK.
    The harness only ever calls complete() — never provider-specific methods.
    """

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """e.g. 'anthropic', 'openai', 'ollama'"""

    @abstractmethod
    async def complete(
        self,
        messages: list[ModelMessage],
        tools: list[ToolSchema],
        model: str,
        system_prompt: str = "",
        max_tokens: int = 4096,
    ) -> ModelResponse:
        """
        Send a completion request to the model.

        Args:
            messages: Conversation history. Content has already been filtered by IOFilter.
            tools: Pre-scoped tool schemas. Only tools the harness has permitted are included.
            model: Model identifier string (provider-specific).
            system_prompt: Optional system prompt. Pre-filtered by IOFilter.
            max_tokens: Maximum tokens in the response.

        Returns:
            Normalized ModelResponse.

        Raises:
            AdapterError: On any provider-side error.
        """
