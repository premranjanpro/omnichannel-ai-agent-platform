"""Native Anthropic Messages API adapter implementing the common LLMProvider contract."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from app.llm.base import (
    ChatMessage,
    LLMProvider,
    LLMResponse,
    LLMToolResponse,
    StreamChunk,
    ToolCallProposal,
    ToolSpec,
)


class AnthropicProvider(LLMProvider):
    """Adapter for Anthropic's native `/v1/messages` API."""

    provider_name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.anthropic.com/v1",
        anthropic_version: str = "2023-06-01",
        max_tokens: int = 2048,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.anthropic_version = anthropic_version
        self.max_tokens = max_tokens
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": self.anthropic_version,
        }

    @staticmethod
    def _split_messages(messages: list[ChatMessage]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        serialized: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                if m.content:
                    system_parts.append(m.content)
            elif m.role == "tool":
                serialized.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": m.tool_call_id or "tool_call_1",
                                "content": m.content,
                            }
                        ],
                    }
                )
            else:
                role = "assistant" if m.role == "assistant" else "user"
                serialized.append({"role": role, "content": m.content})
        return "\n\n".join(system_parts), serialized

    @staticmethod
    def _parse_blocks(data: dict[str, Any]) -> tuple[str, list[ToolCallProposal]]:
        text_parts: list[str] = []
        proposals: list[ToolCallProposal] = []
        for block in data.get("content") or []:
            b_type = block.get("type")
            if b_type == "text":
                text_parts.append(str(block.get("text") or ""))
            elif b_type == "tool_use":
                raw_in = block.get("input") or {}
                proposals.append(
                    ToolCallProposal(
                        id=str(block.get("id") or "toolu_1"),
                        name=str(block.get("name") or ""),
                        arguments=dict(raw_in) if isinstance(raw_in, dict) else {},
                    )
                )
        return "".join(text_parts), proposals

    async def generate(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> LLMResponse:
        system_prompt, serialized = self._split_messages(messages)
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": self.max_tokens,
            "temperature": temperature,
            "messages": serialized,
        }
        if system_prompt:
            payload["system"] = system_prompt

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(22.0, connect=8.0),
            transport=self._transport,
        ) as client:
            resp = await client.post(
                f"{self.base_url}/messages",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        content, _ = self._parse_blocks(data)
        usage = data.get("usage") or {}
        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=data.get("model", model),
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
        )

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> LLMToolResponse:
        if not tools:
            return await super().generate_with_tools(messages, tools, model=model, temperature=temperature)

        system_prompt, serialized = self._split_messages(messages)
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": self.max_tokens,
            "temperature": temperature,
            "messages": serialized,
            "tools": [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.parameters_schema or {"type": "object", "properties": {}},
                }
                for t in tools
            ],
        }
        if system_prompt:
            payload["system"] = system_prompt

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(22.0, connect=8.0),
            transport=self._transport,
        ) as client:
            resp = await client.post(
                f"{self.base_url}/messages",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        content, proposals = self._parse_blocks(data)
        usage = data.get("usage") or {}
        return LLMToolResponse(
            content=content,
            tool_calls=proposals,
            provider=self.provider_name,
            model=data.get("model", model),
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
        )

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> AsyncIterator[StreamChunk]:
        system_prompt, serialized = self._split_messages(messages)
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": self.max_tokens,
            "temperature": temperature,
            "stream": True,
            "messages": serialized,
        }
        if system_prompt:
            payload["system"] = system_prompt

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(22.0, connect=8.0),
            transport=self._transport,
        ) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/messages",
                headers=self._headers(),
                json=payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    raw = line[6:].strip()
                    event_json = json.loads(raw)
                    ev_type = event_json.get("type")
                    if ev_type == "content_block_delta":
                        delta = (event_json.get("delta") or {}).get("text") or ""
                        if delta:
                            yield StreamChunk(delta=delta, done=False)
                    elif ev_type == "message_stop":
                        yield StreamChunk(delta="", done=True)
                        break
