import re
from collections.abc import AsyncIterator

from app.llm.base import (
    ChatMessage,
    LLMProvider,
    LLMResponse,
    LLMToolResponse,
    StreamChunk,
    ToolCallProposal,
    ToolSpec,
)

_EVENT_ID_RE = re.compile(r"\b(gcal_[a-zA-Z0-9_]+)\b")
_EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")


class MockLLMProvider(LLMProvider):
    """Deterministic mock LLM provider with tool-proposal support for offline tests."""

    provider_name = "mock"

    def _build_reply(self, messages: list[ChatMessage], model: str) -> str:
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        tool_msgs = [m.content for m in messages if m.role == "tool"]
        if tool_msgs:
            return f"Done! Here are the details from your request: {tool_msgs[-1]}"
        low = last_user.lower()
        if "service" in low or "offer" in low:
            return "We offer 24/7 AI support, instant appointment booking, order/status updates, and live human handoff whenever you need it. How can I help you today?"
        if "book" in low or "appointment" in low:
            return "I can help you book an appointment right away! Please share your preferred date and time."
        if "schedule" in low:
            return "Sure — please share your registered mobile number or email so I can check your upcoming schedule."
        return f"Thanks for reaching out! Regarding '{last_user}', I am here to help. Could you share a bit more detail?"

    async def generate(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> LLMResponse:
        reply = self._build_reply(messages, model)
        in_tokens = sum(max(1, len(m.content.split())) for m in messages)
        out_tokens = max(1, len(reply.split()))
        return LLMResponse(
            content=reply,
            provider=self.provider_name,
            model=model,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
        )

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> LLMToolResponse:
        # Stop tool-calling loop once a tool result has been fed back
        if messages and messages[-1].role == "tool":
            res = await self.generate(messages, model=model, temperature=temperature)
            return LLMToolResponse(
                content=res.content,
                tool_calls=[],
                provider=res.provider,
                model=res.model,
                input_tokens=res.input_tokens,
                output_tokens=res.output_tokens,
            )

        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        lower = last_user.lower()
        tool_map = {t.name: t for t in tools}
        proposals: list[ToolCallProposal] = []

        def find_tool(suffix: str) -> str | None:
            if suffix in tool_map:
                return suffix
            for name in tool_map:
                if name.endswith(f"__{suffix}"):
                    return name
            return None

        # Dynamic intent -> available tool matching (only proposes tools that actually exist for tenant)
        if "reschedule" in lower and (t := find_tool("reschedule_event")):
            ev_match = _EVENT_ID_RE.search(last_user)
            proposals.append(
                ToolCallProposal(
                    id="call_mock_1",
                    name=t,
                    arguments={
                        "event_id": ev_match.group(1) if ev_match else "gcal_evt_101",
                        "new_start_iso": "2026-12-07T15:00:00Z",
                    },
                )
            )
        elif ("cancel" in lower or "delete" in lower) and "event" in lower or (
            "cancel" in lower and "appointment" in lower
        ):
            if t := find_tool("cancel_event"):
                ev_match = _EVENT_ID_RE.search(last_user)
                proposals.append(
                    ToolCallProposal(
                        id="call_mock_1",
                        name=t,
                        arguments={"event_id": ev_match.group(1) if ev_match else "gcal_evt_101"},
                    )
                )
        elif ("list" in lower or "show" in lower or "check" in lower) and (
            "calendar" in lower or "event" in lower or "schedule" in lower or "slot" in lower
        ):
            if t := (find_tool("list_events") or find_tool("check_availability")):
                proposals.append(ToolCallProposal(id="call_mock_1", name=t, arguments={"query": last_user[:40]}))
        elif ("book" in lower or "schedule" in lower or "create" in lower) and (
            "appointment" in lower or "meeting" in lower or "ptm" in lower or "interview" in lower or "calendar" in lower
        ):
            if t := find_tool("book_appointment"):
                proposals.append(
                    ToolCallProposal(
                        id="call_mock_1",
                        name=t,
                        arguments={"summary": last_user[:80]},
                    )
                )
        elif ("search" in lower or "find" in lower or "check" in lower) and (
            "email" in lower or "gmail" in lower or "inbox" in lower
        ):
            if t := find_tool("search_emails"):
                proposals.append(ToolCallProposal(id="call_mock_1", name=t, arguments={"query": last_user[:50]}))
        elif "draft" in lower and ("email" in lower or "gmail" in lower):
            if t := find_tool("create_gmail_draft"):
                em = _EMAIL_RE.search(last_user)
                proposals.append(
                    ToolCallProposal(
                        id="call_mock_1",
                        name=t,
                        arguments={
                            "to_email": em.group(0) if em else "user@example.com",
                            "subject": "Follow-up from AI Assistant",
                            "body": last_user,
                        },
                    )
                )
        elif "send" in lower and ("email" in lower or "gmail" in lower):
            if t := find_tool("send_gmail"):
                em = _EMAIL_RE.search(last_user)
                proposals.append(
                    ToolCallProposal(
                        id="call_mock_1",
                        name=t,
                        arguments={
                            "to_email": em.group(0) if em else "user@example.com",
                            "subject": "Message from AI Assistant",
                            "body": last_user,
                        },
                    )
                )

        if proposals:
            return LLMToolResponse(
                content="",
                tool_calls=proposals,
                provider=self.provider_name,
                model=model,
                input_tokens=15,
                output_tokens=10,
            )

        res = await self.generate(messages, model=model, temperature=temperature)
        return LLMToolResponse(
            content=res.content,
            tool_calls=[],
            provider=res.provider,
            model=res.model,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
        )

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.3,
    ) -> AsyncIterator[StreamChunk]:
        reply = self._build_reply(messages, model)
        in_tokens = sum(max(1, len(m.content.split())) for m in messages)
        words = reply.split(" ")
        for idx, word in enumerate(words):
            piece = word if idx == 0 else f" {word}"
            yield StreamChunk(delta=piece, done=False)
        yield StreamChunk(
            delta="",
            done=True,
            input_tokens=in_tokens,
            output_tokens=len(words),
        )
