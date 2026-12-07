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


class OpenAICompatibleProvider(LLMProvider):
    """Adapter for OpenAI, Groq, OpenRouter, Gemini OpenAI-compat, and Ollama."""

    def __init__(self, *, provider_name: str, api_key: str, base_url: str) -> None:
        self.provider_name = provider_name
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def generate(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> LLMResponse:
        payload = {
            "model": model,
            "temperature": temperature,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(22.0, connect=8.0)) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        content = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage") or {}
        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=data.get("model", model),
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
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
            return await super().generate_with_tools(
                messages, tools, model=model, temperature=temperature
            )

        serialized_msgs: list[dict[str, Any]] = []
        for m in messages:
            item: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.tool_call_id:
                item["tool_call_id"] = m.tool_call_id
            if m.name:
                item["name"] = m.name
            serialized_msgs.append(item)

        payload = {
            "model": model,
            "temperature": temperature,
            "messages": serialized_msgs,
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters_schema
                        or {"type": "object", "properties": {}},
                    },
                }
                for t in tools
            ],
            "tool_choice": "auto",
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(22.0, connect=8.0)) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        msg = data["choices"][0]["message"]
        usage = data.get("usage") or {}
        proposals: list[ToolCallProposal] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            proposals.append(
                ToolCallProposal(
                    id=str(tc.get("id", "call_1")),
                    name=str(fn.get("name", "")),
                    arguments=parsed_args,
                )
            )

        return LLMToolResponse(
            content=msg.get("content") or "",
            tool_calls=proposals,
            provider=self.provider_name,
            model=data.get("model", model),
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
        )

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> AsyncIterator[StreamChunk]:
        payload = {
            "model": model,
            "temperature": temperature,
            "stream": True,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(22.0, connect=8.0)) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    raw = line[6:].strip()
                    if raw == "[DONE]":
                        yield StreamChunk(delta="", done=True)
                        break
                    chunk_json = json.loads(raw)
                    delta = chunk_json["choices"][0].get("delta", {}).get("content") or ""
                    if delta:
                        yield StreamChunk(delta=delta, done=False)
