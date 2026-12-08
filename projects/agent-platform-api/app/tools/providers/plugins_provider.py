"""Marketplace Plugin ToolProvider adapter."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.rbac import record_audit_event
from app.core.vault import decrypt_secret_dict
from app.database.models import AgentScheduleConfig, SecretVaultEntry, TenantPlugin
from app.integrations.google_oauth import get_valid_google_credentials
from app.llm.base import ToolSpec
from app.plugins.registry import get_plugin
from app.tools.contracts import RegisteredToolBinding, ToolExecutionContext, ToolProvider
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def _fetch_allowed_tools(db: AsyncSession, *, tenant_id: UUID, agent_id: UUID) -> set[str]:
    allowed_raw = (
        await db.execute(
            select(AgentScheduleConfig.allowed_tool_names_json).where(
                AgentScheduleConfig.agent_id == agent_id,
                AgentScheduleConfig.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    return {str(x) for x in (allowed_raw or []) if x}


class PluginToolProvider(ToolProvider):
    provider_kind = "plugin"

    async def discover_tools(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        audience_role: str = "all",
        allowed_set: set[str] | None = None,
        respect_agent_allowlist: bool = True,
        existing_bindings: dict[str, RegisteredToolBinding] | None = None,
    ) -> dict[str, RegisteredToolBinding]:
        bindings: dict[str, RegisteredToolBinding] = {}
        eff_allowed = allowed_set or set()
        tp_res = await db.execute(
            select(TenantPlugin).where(
                TenantPlugin.tenant_id == tenant_id,
                TenantPlugin.is_enabled.is_(True),
            )
        )
        for tp in tp_res.scalars().all():
            plugin = get_plugin(tp.plugin_id)
            if plugin is None:
                continue
            tp_cfg = tp.config_json if isinstance(tp.config_json, dict) else {}
            tp_allowed_agents = tp_cfg.get("allowed_agents")
            if (
                isinstance(tp_allowed_agents, list)
                and tp_allowed_agents
                and str(agent_id) not in {str(x) for x in tp_allowed_agents}
            ):
                continue
            for t_def in plugin.manifest.tools:
                fq_name = f"{tp.plugin_id}__{t_def.name}"
                if respect_agent_allowlist and (
                    not eff_allowed
                    or (
                        fq_name not in eff_allowed
                        and t_def.name not in eff_allowed
                        and f"{tp.plugin_id}:*" not in eff_allowed
                    )
                ):
                    continue
                bindings[fq_name] = RegisteredToolBinding(
                    spec=ToolSpec(
                        name=fq_name,
                        description=f"[{plugin.manifest.name}] {t_def.description}",
                        parameters_schema=t_def.parameters_schema,
                    ),
                    kind="plugin",
                    plugin_id=tp.plugin_id,
                    raw_tool_name=t_def.name,
                    vault_entry_id=tp.vault_entry_id,
                )
        return bindings

    async def execute_tool(
        self,
        db: AsyncSession,
        *,
        ctx: ToolExecutionContext,
        binding: RegisteredToolBinding,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        if not binding.plugin_id or not binding.vault_entry_id:
            return {"error": "Unsupported tool binding"}

        if ctx.agent_id is not None:
            allowed_set = await _fetch_allowed_tools(db, tenant_id=ctx.tenant_id, agent_id=ctx.agent_id)
            if not allowed_set or (
                binding.spec.name not in allowed_set
                and binding.raw_tool_name not in allowed_set
                and f"{binding.plugin_id}:*" not in allowed_set
            ):
                return {
                    "is_error": True,
                    "error": f"Agent is not authorized to call plugin tool '{binding.raw_tool_name}'.",
                }
        tp = (
            await db.execute(
                select(TenantPlugin).where(
                    TenantPlugin.tenant_id == ctx.tenant_id,
                    TenantPlugin.plugin_id == binding.plugin_id,
                    TenantPlugin.is_enabled.is_(True),
                )
            )
        ).scalar_one_or_none()
        if tp is None:
            return {"error": f"Plugin '{binding.plugin_id}' is not enabled for tenant."}
        tp_cfg = tp.config_json if isinstance(tp.config_json, dict) else {}
        tp_allowed_agents = tp_cfg.get("allowed_agents")
        if (
            isinstance(tp_allowed_agents, list)
            and tp_allowed_agents
            and ctx.agent_id is not None
            and str(ctx.agent_id) not in {str(x) for x in tp_allowed_agents}
        ):
            return {
                "is_error": True,
                "error": f"Agent is not authorized to call plugin '{binding.plugin_id}'.",
            }

        plugin = get_plugin(binding.plugin_id)
        vault = await db.get(SecretVaultEntry, binding.vault_entry_id)
        if plugin is None or vault is None or vault.tenant_id != ctx.tenant_id:
            return {"error": "Plugin or credentials missing"}
        if binding.plugin_id in {"google-calendar", "gmail"}:
            creds = await get_valid_google_credentials(db, vault)
        else:
            creds = decrypt_secret_dict(vault.encrypted_blob)
        res = await plugin.execute_tool(binding.raw_tool_name, arguments, creds)
        await record_audit_event(
            db,
            tenant_id=ctx.tenant_id,
            actor_user_id=None,
            action="capability.plugin_executed",
            target_type="plugin",
            target_id=f"{binding.plugin_id}:{binding.raw_tool_name}",
        )
        return {"plugin_id": binding.plugin_id, "tool_name": binding.raw_tool_name, "result": res}
