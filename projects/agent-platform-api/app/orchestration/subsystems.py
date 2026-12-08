"""Modular Agent Brain Subsystem Contracts & Registry.

Separates the Agent Brain's internal responsibilities into independent,
replaceable contracts without merging them into one monolithic class:
- Reasoning & model resolution (`ReasoningPort`)
- Context & memory (`ContextMemoryPort`)
- Knowledge retrieval (`KnowledgeRetrievalPort`)
- Tool selection (`ToolSelectionPort`)
- Tool execution (`ToolExecutionPort`)
- Workflow orchestration (`WorkflowOrchestrationPort`)
- Response post-processing (`ResponseGuardPort`)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class KnowledgeRetrievalPort(Protocol):
    async def retrieve(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        knowledge_base_ids: list[UUID],
        query: str,
        history_user_texts: list[str],
    ) -> Any: ...


class ToolSelectionPort(Protocol):
    async def collect_tools(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        audience_role: str,
        role_limits: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def select_tools(
        self,
        query: str,
        bindings: dict[str, Any],
        *,
        top_k: int = 7,
        always_include_names: set[str] | None = None,
    ) -> list[Any]: ...


class ToolExecutionPort(Protocol):
    async def execute(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        conversation_id: UUID,
        binding: Any,
        arguments: dict[str, Any],
        server_approved: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]: ...


class WorkflowOrchestrationPort(Protocol):
    async def advance_flow(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        conversation_id: UUID,
        user_role: str,
        user_message: str,
    ) -> Any: ...


class ContextMemoryPort(Protocol):
    def build_customer_prompt(self, customer_profile: Any) -> str: ...

    async def load_working_memory(self, db: AsyncSession, *, conversation_id: UUID) -> dict[str, Any]: ...

    def format_working_memory(self, memory: dict[str, Any]) -> str: ...

    async def save_turn_memory(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        conversation_id: UUID,
        customer_profile: Any,
        working_mem: dict[str, Any],
        user_text: str,
        assistant_reply: str,
        actions_performed: list[dict[str, Any]],
        campaign_code: str | None = None,
    ) -> None: ...


class ReasoningPort(Protocol):
    async def resolve_models(
        self,
        db: AsyncSession,
        *,
        primary_model_config_id: UUID | None,
        fallback_model_ids: list[str | UUID] | None,
        fallback_provider: str,
        fallback_model: str,
    ) -> list[tuple[Any, str, str]]: ...


class ResponseGuardPort(Protocol):
    def check_response(
        self,
        *,
        reply: str,
        user_text: str,
        entries: list[dict[str, Any]],
        actions_performed: list[dict[str, Any]],
    ) -> tuple[bool, str | None]: ...


# ---------------------------------------------------------------------------
# Default Subsystem Implementations
# ---------------------------------------------------------------------------
class DefaultKnowledgeRetrievalPort:
    async def retrieve(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        knowledge_base_ids: list[UUID],
        query: str,
        history_user_texts: list[str],
    ) -> Any:
        from app.rag.pipeline import run_rag_pipeline

        return await run_rag_pipeline(
            db,
            tenant_id=tenant_id,
            knowledge_base_ids=knowledge_base_ids,
            query=query,
            history_user_texts=history_user_texts,
        )


class DefaultToolSelectionPort:
    async def collect_tools(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        audience_role: str,
        role_limits: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        from app.tools.unified_registry import collect_agent_tools

        return await collect_agent_tools(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            audience_role=audience_role,
            role_limits=role_limits,
        )

    def select_tools(
        self,
        query: str,
        bindings: dict[str, Any],
        *,
        top_k: int = 7,
        always_include_names: set[str] | None = None,
        selector_name: str | None = None,
    ) -> list[Any]:
        from app.orchestration.interfaces import resolve_tool_selector
        from app.tools.discovery import discover_relevant_tools

        custom_selector = resolve_tool_selector(selector_name)
        if custom_selector is not None:
            candidates = [
                {"name": name, "description": b.spec.description, "binding": b}
                for name, b in bindings.items()
            ]
            chosen = custom_selector(query=query, candidates=candidates, max_tools=top_k)
            specs: list[Any] = []
            for item in chosen:
                binding = item.get("binding") if isinstance(item, dict) else None
                if binding is None and isinstance(item, dict) and item.get("name") in bindings:
                    binding = bindings[item["name"]]
                if binding is not None:
                    specs.append(binding.spec)
            return specs

        return discover_relevant_tools(
            query,
            bindings,
            top_k=top_k,
            always_include_names=always_include_names,
        )


class DefaultToolExecutionPort:
    async def execute(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        conversation_id: UUID,
        binding: Any,
        arguments: dict[str, Any],
        server_approved: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        from app.tools.unified_registry import execute_unified_tool

        return await execute_unified_tool(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            binding=binding,
            arguments=arguments,
            server_approved=server_approved,
            dry_run=dry_run,
        )


class DefaultWorkflowOrchestrationPort:
    async def advance_flow(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        conversation_id: UUID,
        user_role: str,
        user_message: str,
    ) -> Any:
        from app.workflows.conversational_flow import advance_conversation_flow

        return await advance_conversation_flow(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            user_role=user_role,
            user_message=user_message,
        )


class DefaultContextMemoryPort:
    def build_customer_prompt(self, customer_profile: Any) -> str:
        from app.customers.service import build_customer_memory_prompt

        return build_customer_memory_prompt(customer_profile)

    async def load_working_memory(self, db: AsyncSession, *, conversation_id: UUID) -> dict[str, Any]:
        from app.orchestration.working_memory import load_conversation_working_memory

        return await load_conversation_working_memory(db, conversation_id=conversation_id)

    def format_working_memory(self, memory: dict[str, Any]) -> str:
        from app.orchestration.working_memory import format_working_memory_prompt

        return format_working_memory_prompt(memory)

    async def save_turn_memory(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        conversation_id: UUID,
        customer_profile: Any,
        working_mem: dict[str, Any],
        user_text: str,
        assistant_reply: str,
        actions_performed: list[dict[str, Any]],
        campaign_code: str | None = None,
    ) -> None:
        from app.customers.service import update_customer_memories
        from app.orchestration.planner import extract_entities_from_text
        from app.orchestration.working_memory import merge_working_memory, save_conversation_working_memory

        update_customer_memories(customer_profile, user_text=user_text, assistant_reply=assistant_reply)
        extracted_slots = extract_entities_from_text(user_text)
        quote_id_found: str | None = None
        quote_num_found: str | None = None
        lead_id_found: str | None = None
        for act in actions_performed:
            ares = act.get("result")
            if isinstance(ares, dict):
                if ares.get("quote_number"):
                    quote_num_found = str(ares["quote_number"])
                    quote_id_found = str(ares.get("id") or ares.get("quotation_id") or "") or quote_id_found
                if ares.get("lead_id") or ares.get("lead_record_id"):
                    lead_id_found = str(ares.get("lead_id") or ares.get("lead_record_id"))
        updated_wm = merge_working_memory(
            working_mem,
            slots=extracted_slots,
            active_lead_id=lead_id_found,
            active_quotation_id=quote_id_found,
            active_quote_number=quote_num_found,
            campaign_code=campaign_code or None,
        )
        await save_conversation_working_memory(
            db,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            memory=updated_wm,
        )


class DefaultReasoningPort:
    async def resolve_models(
        self,
        db: AsyncSession,
        *,
        primary_model_config_id: UUID | None,
        fallback_model_ids: list[str | UUID] | None,
        fallback_provider: str,
        fallback_model: str,
    ) -> list[tuple[Any, str, str]]:
        from app.llm.factory import resolve_llm_with_failover

        return await resolve_llm_with_failover(
            db,
            primary_model_config_id=primary_model_config_id,
            fallback_model_ids=fallback_model_ids,
            fallback_provider=fallback_provider,
            fallback_model=fallback_model,
        )


class DefaultResponseGuardPort:
    def check_response(
        self,
        *,
        reply: str,
        user_text: str,
        entries: list[dict[str, Any]],
        actions_performed: list[dict[str, Any]],
    ) -> tuple[bool, str | None]:
        from app.autopilot.capability_resolver import check_honesty_violation, extract_successful_live_tools

        live_tools_executed = extract_successful_live_tools(actions_performed)
        return check_honesty_violation(
            reply=reply,
            user_text=user_text,
            entries=entries,
            live_tools_executed=live_tools_executed,
        )


@dataclass
class BrainSubsystems:
    """Composable bundle of independent Brain subsystem ports."""

    knowledge: KnowledgeRetrievalPort = field(default_factory=DefaultKnowledgeRetrievalPort)
    tool_selection: ToolSelectionPort = field(default_factory=DefaultToolSelectionPort)
    tool_execution: ToolExecutionPort = field(default_factory=DefaultToolExecutionPort)
    workflow: WorkflowOrchestrationPort = field(default_factory=DefaultWorkflowOrchestrationPort)
    context_memory: ContextMemoryPort = field(default_factory=DefaultContextMemoryPort)
    reasoning: ReasoningPort = field(default_factory=DefaultReasoningPort)
    response_guard: ResponseGuardPort = field(default_factory=DefaultResponseGuardPort)


_ACTIVE_SUBSYSTEMS = BrainSubsystems()


def get_brain_subsystems() -> BrainSubsystems:
    return _ACTIVE_SUBSYSTEMS


def register_brain_subsystems(subsystems: BrainSubsystems) -> None:
    global _ACTIVE_SUBSYSTEMS
    _ACTIVE_SUBSYSTEMS = subsystems


def reset_brain_subsystems() -> None:
    global _ACTIVE_SUBSYSTEMS
    _ACTIVE_SUBSYSTEMS = BrainSubsystems()
