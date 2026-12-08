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
        import json

        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        tool_msgs = [m.content for m in messages if m.role == "tool"]
        if tool_msgs:
            raw = tool_msgs[-1]
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and isinstance(parsed.get("untrusted_tool_output"), dict):
                    parsed = parsed["untrusted_tool_output"]
                reaction = str(parsed.get("ai_reaction_instruction") or "").strip()
                res_data = parsed.get("result")
                if res_data is None and isinstance(parsed, dict):
                    res_data = {k: v for k, v in parsed.items() if k not in {"ai_reaction_instruction", "security_note"}}
                if isinstance(res_data, dict) and res_data:
                    summary = ", ".join(f"{k}: {v}" for k, v in list(res_data.items())[:6])
                    if reaction:
                        return f"{reaction} ({summary})"
                    return f"Done! Here are your confirmed details — {summary}."
            except Exception:
                pass
            return f"Done! Here are the details from your request: {raw}"

        # Surface verified RAG excerpts when available (grounding in tenant's own docs)
        for m in messages:
            if m.role == "system" and "Use these verified excerpts:" in m.content:
                lines = [
                    ln.strip()
                    for ln in m.content.split("Use these verified excerpts:", 1)[1].splitlines()
                    if ln.strip() and not ln.strip().startswith("RAG Confidence Gate")
                ]
                if lines:
                    cleaned = "\n".join(lines[:3])
                    return f"{cleaned}\n\nWould you like me to proceed with a booking, quotation, or payment link?"

        # Persona-aware dynamic fallback using the tenant agent's system_prompt
        persona = next((m.content for m in messages if m.role == "system"), "").strip()
        persona_intro = persona.split(".")[0].strip() if persona else "I am your AI assistant"
        low = last_user.lower()
        if any(w in low for w in ("book", "appointment", "visit", "order", "package", "quote", "itinerary")):
            return f"{persona_intro}. I can help you with '{last_user}' right away! Please share your name, preferred date/destination, and contact details so I can confirm and send your quotation."
        return f"{persona_intro}. How can I assist you with '{last_user}' today?"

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
        else:
            # Dynamic zero-hardcoding tool scorer over all tenant/role-scoped ToolSpecs
            action_verbs = {
                "book", "order", "estimate", "quote", "check", "earning", "earnings",
                "payout", "invoice", "schedule", "reserve", "buy", "pay", "status",
                "queue", "commission", "checklist", "pickup", "roster", "card", "fee",
                "eligibility", "follow", "followup", "doctors", "courses",
            }
            stopwords = {"the", "a", "an", "to", "for", "of", "in", "on", "i", "me", "my", "is", "are", "want", "need", "please", "can", "you", "show", "get", "what"}
            user_tokens = {w.strip("?!.,") for w in lower.split() if w.strip("?!.,") not in stopwords}
            if user_tokens & action_verbs:
                best_tool: ToolSpec | None = None
                best_score = 0
                for spec in tools:
                    # Skip generic lifecycle tools unless explicitly asked
                    if spec.name in {"capture_and_analyze_lead", "schedule_followup", "book_appointment_or_service"}:
                        continue
                    hay = f"{spec.name.replace('_', ' ')} {spec.description}".lower()
                    hay_tokens = {w.strip("?!.,") for w in hay.split()}
                    overlap = len(user_tokens & hay_tokens)
                    if overlap > best_score:
                        best_score = overlap
                        best_tool = spec
                if best_tool is not None and best_score >= 1:
                    dyn_args: dict = {}
                    if "kashmir" in lower:
                        dyn_args["destination"] = "Kashmir"
                    elif "goa" in lower:
                        dyn_args["destination"] = "Goa"
                    elif "manali" in lower:
                        dyn_args["destination"] = "Manali"
                    elif "kerala" in lower:
                        dyn_args["destination"] = "Kerala"
                    proposals.append(ToolCallProposal(id="call_mock_1", name=best_tool.name, arguments=dyn_args))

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
