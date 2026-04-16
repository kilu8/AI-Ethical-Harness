"""
Anthropic adapter — wraps the Anthropic SDK.

Requires: ANTHROPIC_API_KEY in environment.
Install:  pip install anthropic
"""

from __future__ import annotations

import os
from typing import Any

import anthropic

from adapters.base import ModelAdapter, ModelMessage, ModelResponse, ToolCall, ToolSchema
from exceptions import AdapterError


class AnthropicAdapter(ModelAdapter):
    """
    Adapter for Anthropic Claude models.

    Uses prompt caching on the system prompt and tools where possible
    to reduce latency and token cost on repeated harness calls.
    """

    def __init__(self, api_key: str | None = None) -> None:
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key or os.environ["ANTHROPIC_API_KEY"]
        )

    @property
    def provider_name(self) -> str:
        return "anthropic"

    async def complete(
        self,
        messages: list[ModelMessage],
        tools: list[ToolSchema],
        model: str = "claude-sonnet-4-6",
        system_prompt: str = "",
        max_tokens: int = 4096,
    ) -> ModelResponse:
        try:
            sdk_messages = [
                {"role": m.role, "content": m.content}
                for m in messages
                if m.role != "system"
            ]

            sdk_tools = [self._to_sdk_tool(t) for t in tools]

            kwargs: dict[str, Any] = {
                "model": model,
                "max_tokens": max_tokens,
                "messages": sdk_messages,
            }

            if system_prompt:
                # Cache the system prompt — it's identical across harness calls
                kwargs["system"] = [
                    {
                        "type": "text",
                        "text": system_prompt,
                        "cache_control": {"type": "ephemeral"},
                    }
                ]

            if sdk_tools:
                kwargs["tools"] = sdk_tools

            response = await self._client.messages.create(**kwargs)

            tool_calls = []
            content_text = ""

            for block in response.content:
                if block.type == "text":
                    content_text += block.text
                elif block.type == "tool_use":
                    tool_calls.append(
                        ToolCall(
                            tool_name=block.name,
                            args=block.input,
                            call_id=block.id,
                        )
                    )

            return ModelResponse(
                content=content_text,
                tool_calls=tool_calls,
                stop_reason=response.stop_reason or "",
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                raw=response,
            )

        except anthropic.APIError as e:
            raise AdapterError("anthropic", str(e)) from e

    def _to_sdk_tool(self, tool: ToolSchema) -> dict[str, Any]:
        return {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.parameters or {"type": "object", "properties": {}},
        }
