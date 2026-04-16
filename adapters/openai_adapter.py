"""
OpenAI adapter — wraps the OpenAI SDK.

Requires: OPENAI_API_KEY in environment.
Install:  pip install openai
"""

from __future__ import annotations

import os
from typing import Any

from adapters.base import ModelAdapter, ModelMessage, ModelResponse, ToolCall, ToolSchema
from exceptions import AdapterError

try:
    import openai
    _OPENAI_AVAILABLE = True
except ImportError:
    _OPENAI_AVAILABLE = False


class OpenAIAdapter(ModelAdapter):

    def __init__(self, api_key: str | None = None) -> None:
        if not _OPENAI_AVAILABLE:
            raise ImportError("openai package is not installed. Run: pip install openai")
        self._client = openai.AsyncOpenAI(
            api_key=api_key or os.environ["OPENAI_API_KEY"]
        )

    @property
    def provider_name(self) -> str:
        return "openai"

    async def complete(
        self,
        messages: list[ModelMessage],
        tools: list[ToolSchema],
        model: str = "gpt-4o",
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
                "max_tokens": max_tokens,
                "messages": sdk_messages,
            }

            if tools:
                kwargs["tools"] = [self._to_sdk_tool(t) for t in tools]
                kwargs["tool_choice"] = "auto"

            response = await self._client.chat.completions.create(**kwargs)
            choice = response.choices[0]
            msg = choice.message

            tool_calls = []
            if msg.tool_calls:
                import json
                for tc in msg.tool_calls:
                    tool_calls.append(
                        ToolCall(
                            tool_name=tc.function.name,
                            args=json.loads(tc.function.arguments),
                            call_id=tc.id,
                        )
                    )

            return ModelResponse(
                content=msg.content or "",
                tool_calls=tool_calls,
                stop_reason=choice.finish_reason or "",
                input_tokens=response.usage.prompt_tokens if response.usage else 0,
                output_tokens=response.usage.completion_tokens if response.usage else 0,
                raw=response,
            )

        except Exception as e:
            raise AdapterError("openai", str(e)) from e

    def _to_sdk_tool(self, tool: ToolSchema) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters or {"type": "object", "properties": {}},
            },
        }
