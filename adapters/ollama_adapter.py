"""
Ollama adapter — wraps the Ollama REST API for local models.

Requires: Ollama running at OLLAMA_BASE_URL (default: http://localhost:11434).
Install:  pip install ollama
"""

from __future__ import annotations

import os
from typing import Any

from adapters.base import ModelAdapter, ModelMessage, ModelResponse, ToolCall, ToolSchema
from exceptions import AdapterError

try:
    import ollama as ollama_sdk
    _OLLAMA_AVAILABLE = True
except ImportError:
    _OLLAMA_AVAILABLE = False


class OllamaAdapter(ModelAdapter):

    def __init__(self, base_url: str | None = None) -> None:
        if not _OLLAMA_AVAILABLE:
            raise ImportError("ollama package is not installed. Run: pip install ollama")
        self._base_url = base_url or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        self._client = ollama_sdk.AsyncClient(host=self._base_url)

    @property
    def provider_name(self) -> str:
        return "ollama"

    async def complete(
        self,
        messages: list[ModelMessage],
        tools: list[ToolSchema],
        model: str = "llama3.2",
        system_prompt: str = "",
        max_tokens: int = 4096,
    ) -> ModelResponse:
        try:
            sdk_messages: list[dict[str, Any]] = []
            if system_prompt:
                sdk_messages.append({"role": "system", "content": system_prompt})
            sdk_messages += [{"role": m.role, "content": m.content} for m in messages]

            kwargs: dict[str, Any] = {
                "model": model,
                "messages": sdk_messages,
                "options": {"num_predict": max_tokens},
            }

            if tools:
                kwargs["tools"] = [self._to_sdk_tool(t) for t in tools]

            response = await self._client.chat(**kwargs)
            msg = response.message

            tool_calls = []
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                for tc in msg.tool_calls:
                    tool_calls.append(
                        ToolCall(
                            tool_name=tc.function.name,
                            args=tc.function.arguments or {},
                        )
                    )

            return ModelResponse(
                content=msg.content or "",
                tool_calls=tool_calls,
                stop_reason="end_turn" if not tool_calls else "tool_use",
                raw=response,
            )

        except Exception as e:
            raise AdapterError("ollama", str(e)) from e

    def _to_sdk_tool(self, tool: ToolSchema) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters or {"type": "object", "properties": {}},
            },
        }
