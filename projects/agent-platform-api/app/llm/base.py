from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ChatMessage:
    role: str
    content: str
    tool_call_id: str | None = None
    name: str | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters_schema: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolCallProposal:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    content: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int


@dataclass
class LLMToolResponse:
    content: str
    tool_calls: list[ToolCallProposal]
    provider: str
    model: str
    input_tokens: int
    output_tokens: int


@dataclass
class StreamChunk:
    delta: str
    done: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


class LLMProvider(ABC):
    """Provider-neutral interface for chat completion, tool calling, and streaming."""

    provider_name: str

    @abstractmethod
    async def generate(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> LLMResponse:
        """Generate a complete response."""

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> LLMToolResponse:
        """Generate a response or propose tool calls from the provided ToolSpec list."""
        res = await self.generate(messages, model=model, temperature=temperature)
        return LLMToolResponse(
            content=res.content,
            tool_calls=[],
            provider=res.provider,
            model=res.model,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
        )

    @abstractmethod
    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> AsyncIterator[StreamChunk]:
        """Yield incremental response chunks."""
