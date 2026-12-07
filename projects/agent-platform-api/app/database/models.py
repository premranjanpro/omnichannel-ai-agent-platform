import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Base declarative class for all platform models."""


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superadmin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    must_rotate_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mfa_secret_encrypted: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    memberships: Mapped[list["TenantMembership"]] = relationship(back_populates="user")


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    plan: Mapped[str] = mapped_column(String(64), default="free", nullable=False)
    brand_color: Mapped[str] = mapped_column(String(32), default="#4f46e5", nullable=False)
    brand_logo_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    custom_domain: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    industry: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    language: Mapped[str] = mapped_column(String(32), default="en", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    automation_level: Mapped[str] = mapped_column(String(24), default="copilot", nullable=False)
    ui_mode: Mapped[str] = mapped_column(String(24), default="simple", nullable=False)
    autopilot_budget_inr: Mapped[float] = mapped_column(Float, default=50.0, nullable=False)
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    allowed_ips_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    blocked_ips_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    superadmin_allowed_ips_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    superadmin_blocked_ips_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    memberships: Mapped[list["TenantMembership"]] = relationship(back_populates="tenant")
    agents: Mapped[list["Agent"]] = relationship(back_populates="tenant")


class TenantMembership(Base):
    __tablename__ = "tenant_memberships"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_tenant_user"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(32), default="owner", nullable=False)
    allowed_menus_json: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: ["*"], nullable=False
    )
    menu_permissions_json: Mapped[dict[str, list[str]]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    tenant: Mapped["Tenant"] = relationship(back_populates="memberships")
    user: Mapped["User"] = relationship(back_populates="memberships")


class Agent(Base):
    __tablename__ = "agents"
    __table_args__ = (UniqueConstraint("tenant_id", "slug", name="uq_tenant_agent_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    public_slug: Mapped[str] = mapped_column(String(140), unique=True, nullable=False, index=True)
    industry: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    system_prompt: Mapped[str] = mapped_column(
        Text, default="You are a helpful AI assistant.", nullable=False
    )
    llm_provider: Mapped[str] = mapped_column(String(64), default="mock", nullable=False)
    llm_model: Mapped[str] = mapped_column(String(120), default="mock-gpt-4o", nullable=False)
    model_config_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("ai_model_configs.id", ondelete="SET NULL"), nullable=True
    )
    temperature: Mapped[float] = mapped_column(Float, default=0.3, nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    template_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    template_meta_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    published_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    published_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    previous_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    tenant: Mapped["Tenant"] = relationship(back_populates="agents")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="agent")


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel: Mapped[str] = mapped_column(String(32), default="api", nullable=False)
    external_user_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="ai_active", nullable=False)
    session_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    session_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    feedback_state: Mapped[str] = mapped_column(String(24), default="none", nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    agent: Mapped["Agent"] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", order_by="Message.created_at"
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reply_to_message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    embedding_provider: Mapped[str] = mapped_column(String(64), default="mock", nullable=False)
    embedding_model: Mapped[str] = mapped_column(
        String(120), default="text-embedding-3-small", nullable=False
    )
    embedding_dimensions: Mapped[int] = mapped_column(Integer, default=128, nullable=False)
    audience_role: Mapped[str] = mapped_column(String(64), default="all", nullable=False, index=True)
    industry: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    template_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AgentKnowledgeBase(Base):
    __tablename__ = "agent_knowledge_bases"
    __table_args__ = (UniqueConstraint("agent_id", "knowledge_base_id", name="uq_agent_kb"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), default="application/octet-stream", nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    checksum: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="upload", nullable=False)
    owner: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    visibility: Mapped[str] = mapped_column(String(32), default="tenant", nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    section_title: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    paragraph_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    embedding_vector: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    chunks_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApiConnection(Base):
    __tablename__ = "api_connections"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    auth_type: Mapped[str] = mapped_column(String(32), default="none", nullable=False)
    auth_header_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    auth_in: Mapped[str] = mapped_column(String(16), default="header", nullable=False)
    vault_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="SET NULL"), nullable=True
    )
    spec_version: Mapped[str] = mapped_column(String(64), default="1.0.0", nullable=False)
    security_schemes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    allow_private_network: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ApiTool(Base):
    __tablename__ = "api_tools"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_tenant_tool_name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("api_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    schema_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    http_method: Mapped[str] = mapped_column(String(16), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    parameters_schema: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(32), default="read", nullable=False)
    requires_confirmation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending_review", nullable=False)
    audience_role: Mapped[str] = mapped_column(String(64), default="all", nullable=False, index=True)
    response_mapping_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    example_input_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    example_output_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    capability_group: Mapped[str] = mapped_column(String(80), default="general", nullable=False)
    capability_key: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    effect_class: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_status: Mapped[str] = mapped_column(String(32), default="untested", nullable=False)
    event_hooks_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AgentTool(Base):
    __tablename__ = "agent_tools"
    __table_args__ = (UniqueConstraint("agent_id", "tool_id", name="uq_agent_tool"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("api_tools.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ToolExecution(Base):
    __tablename__ = "tool_executions"
    __table_args__ = (Index("ix_tool_exec_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    tool_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("api_tools.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False)
    arguments_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    response_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    selection_reason: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    failure_class: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Flow(Base):
    __tablename__ = "flows"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    nodes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    edges_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    audience_role: Mapped[str] = mapped_column(String(64), default="all", nullable=False, index=True)
    industry: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    template_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class FlowRun(Base):
    __tablename__ = "flow_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    flow_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("flows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    current_node_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    steps_trace_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    flow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("flow_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailDraft(Base):
    __tablename__ = "email_drafts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("approval_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    to_email: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SecretVaultEntry(Base):
    __tablename__ = "secret_vault_entries"
    __table_args__ = (UniqueConstraint("tenant_id", "scope", "name", name="uq_vault_tenant_scope_name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    encrypted_blob: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class TenantPlugin(Base):
    __tablename__ = "tenant_plugins"
    __table_args__ = (UniqueConstraint("tenant_id", "plugin_id", name="uq_tenant_plugin"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plugin_id: Mapped[str] = mapped_column(String(120), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    vault_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class McpConnection(Base):
    __tablename__ = "mcp_connections"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    transport_type: Mapped[str] = mapped_column(String(32), default="http", nullable=False)
    server_url: Mapped[str] = mapped_column(String(500), nullable=False)
    allow_private_network: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    vault_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="SET NULL"), nullable=True
    )
    discovered_tools_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    discovered_resources_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    discovered_prompts_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    tool_policies_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    health_status: Mapped[str] = mapped_column(String(32), default="healthy", nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    circuit_state: Mapped[str] = mapped_column(String(16), default="closed", nullable=False)
    avg_latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_health_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    schema_version: Mapped[str] = mapped_column(String(64), default="1", nullable=False)
    server_version: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class WhatsAppChannel(Base):
    __tablename__ = "whatsapp_channels"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    waba_id: Mapped[str] = mapped_column(String(120), nullable=False)
    phone_number_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    display_phone_number: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    verify_token: Mapped[str] = mapped_column(String(120), nullable=False)
    vault_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class WhatsAppSession(Base):
    __tablename__ = "whatsapp_sessions"
    __table_args__ = (UniqueConstraint("channel_id", "customer_wa_id", name="uq_wa_channel_customer"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("whatsapp_channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    customer_wa_id: Mapped[str] = mapped_column(String(64), nullable=False)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_outbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WhatsAppTemplate(Base):
    __tablename__ = "whatsapp_templates"
    __table_args__ = (
        UniqueConstraint("channel_id", "name", "language", name="uq_wa_tpl_channel_name_lang"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("whatsapp_channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="UTILITY", nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en_US", nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    components_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="approved", nullable=False)
    meta_template_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AIModelConfig(Base):
    __tablename__ = "ai_model_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(160), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    vault_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="SET NULL"), nullable=True
    )
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    input_cost_per_1k_usd: Mapped[float] = mapped_column(Float, default=0.0005, nullable=False)
    output_cost_per_1k_usd: Mapped[float] = mapped_column(Float, default=0.0015, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "channel", "external_id", name="uq_contact_tenant_ch_ext"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    phone_e164: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tags_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    last_message_preview: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unread_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GeneratedFile(Base):
    __tablename__ = "generated_files"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), default="text/csv", nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class BroadcastCampaign(Base):
    __tablename__ = "broadcast_campaigns"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), default="whatsapp", nullable=False)
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("whatsapp_templates.id", ondelete="SET NULL"), nullable=True
    )
    recipients_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    sent_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class VoiceChannel(Base):
    __tablename__ = "voice_channels"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), default="livekit", nullable=False)
    livekit_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    sip_trunk_uri: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    phone_did: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    stt_provider: Mapped[str] = mapped_column(String(64), default="deepgram", nullable=False)
    tts_provider: Mapped[str] = mapped_column(String(64), default="elevenlabs", nullable=False)
    voice_id: Mapped[str] = mapped_column(String(120), default="default", nullable=False)
    vault_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class VoiceCall(Base):
    __tablename__ = "voice_calls"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    voice_channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("voice_channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    room_name: Mapped[str] = mapped_column(String(255), nullable=False)
    caller_number: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    direction: Mapped[str] = mapped_column(String(16), default="inbound", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    recording_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    transcript_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TenantUsageQuota(Base):
    __tablename__ = "tenant_usage_quotas"
    __table_args__ = (Index("ix_tenant_usage_quotas_tenant_id", "tenant_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    plan: Mapped[str] = mapped_column(String(64), default="free", nullable=False)
    monthly_token_limit: Mapped[int] = mapped_column(Integer, default=100_000, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    voice_minutes_limit: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    voice_minutes_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    api_rpm_limit: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class PlatformDefaultConfig(Base):
    __tablename__ = "platform_default_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(64), unique=True, default="default", nullable=False)
    plan: Mapped[str] = mapped_column(String(64), default="pro", nullable=False)
    is_unlimited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    monthly_token_limit: Mapped[int] = mapped_column(Integer, default=500_000, nullable=False)
    daily_token_limit: Mapped[int] = mapped_column(Integer, default=25_000, nullable=False)
    voice_minutes_limit: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    api_rpm_limit: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    max_agents: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    max_knowledge_bases: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    default_public_role: Mapped[str] = mapped_column(String(64), default="customer", nullable=False)
    features_json: Mapped[dict[str, bool]] = mapped_column(
        JSON,
        default=lambda: {
            "allow_public_chat": True,
            "allow_whatsapp": True,
            "allow_voice": True,
            "allow_custom_plugins": True,
            "require_human_approval_for_email": False,
        },
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class TenantControlConfig(Base):
    __tablename__ = "tenant_control_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    is_unlimited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    daily_token_limit: Mapped[int] = mapped_column(Integer, default=25_000, nullable=False)
    max_agents: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    max_knowledge_bases: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    default_public_role: Mapped[str] = mapped_column(String(64), default="customer", nullable=False)
    features_json: Mapped[dict[str, bool]] = mapped_column(
        JSON,
        default=lambda: {
            "allow_public_chat": True,
            "allow_whatsapp": True,
            "allow_voice": True,
            "allow_custom_plugins": True,
            "require_human_approval_for_email": False,
        },
        nullable=False,
    )
    admin_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class EvalSuite(Base):
    __tablename__ = "eval_suites"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    test_cases_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    min_pass_rate: Mapped[float] = mapped_column(Float, default=0.8, nullable=False)
    last_pass_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CustomerProfile(Base):
    """Per-tenant customer profile with separate Short-Term & Long-Term Memory."""

    __tablename__ = "customer_profiles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "external_user_id", name="uq_customer_tenant_ext"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_user_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    audience_role: Mapped[str] = mapped_column(String(64), default="customer", nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(32), default="web_public", nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    phone: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    tags_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preferences_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    short_memory_json: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list, nullable=False)
    long_memory_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class PaymentGatewayConfig(Base):
    """Multi-gateway payment configuration for Platform (Superadmin) or Tenant."""

    __tablename__ = "payment_gateway_configs"
    __table_args__ = (
        Index("ix_pgw_scope", "scope"),
        Index("ix_pgw_tenant_id", "tenant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    scope: Mapped[str] = mapped_column(String(16), default="tenant", nullable=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="test", nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    vault_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class WalletAccount(Base):
    """Dynamic wallet for Tenant, Customer, or Driver."""

    __tablename__ = "wallet_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "owner_type", "owner_id", "currency", name="uq_wallet_owner"),
        Index("ix_wallet_tenant_id", "tenant_id"),
        Index("ix_wallet_owner_id", "owner_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
    )
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(255), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    balance_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class WalletLedger(Base):
    """Immutable audit ledger for wallet credits and debits."""

    __tablename__ = "wallet_ledger"
    __table_args__ = (Index("ix_wledger_wallet_id", "wallet_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    wallet_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("wallet_accounts.id", ondelete="CASCADE"), nullable=False
    )
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    purpose: Mapped[str] = mapped_column(String(64), default="wallet_recharge", nullable=False)
    reference_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PaymentLink(Base):
    """Dynamic payment link for bookings, wallet recharge, drivers, subscriptions, or custom."""

    __tablename__ = "payment_links"
    __table_args__ = (
        Index("ix_plink_short_code", "short_code"),
        Index("ix_plink_tenant_id", "tenant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    short_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    scope: Mapped[str] = mapped_column(String(16), default="tenant", nullable=False, index=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(64), default="custom", nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), default="customer", nullable=False)
    entity_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    payer_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    payer_email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    payer_phone: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    default_gateway_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("payment_gateway_configs.id", ondelete="SET NULL"), nullable=True
    )
    selected_gateway_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("payment_gateway_configs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    created_by: Mapped[str] = mapped_column(String(32), default="admin", nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PaymentTransaction(Base):
    """Idempotent payment attempt & webhook settlement record."""

    __tablename__ = "payment_transactions"
    __table_args__ = (
        Index("ix_ptx_link_id", "payment_link_id"),
        Index("ix_ptx_order_id", "provider_order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    payment_link_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("payment_links.id", ondelete="CASCADE"), nullable=False
    )
    gateway_config_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("payment_gateway_configs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="test", nullable=False)
    provider_order_id: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    provider_payment_id: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="created", nullable=False)
    raw_webhook_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TenantRole(Base):
    """Unified multi-industry roles & Superadmin global role templates (staff + audience)."""

    __tablename__ = "tenant_roles"
    __table_args__ = (UniqueConstraint("tenant_id", "role_key", name="uq_tenant_role_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    role_key: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role_scope: Mapped[str] = mapped_column(String(24), default="audience", nullable=False, index=True)
    industry: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    is_default_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    template_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    menu_permissions_json: Mapped[dict[str, list[str]]] = mapped_column(JSON, default=dict, nullable=False)
    limits_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source_template_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LoginLog(Base):
    """Authentication audit log capturing client IP, user-agent, and status."""

    __tablename__ = "login_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    user_agent: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="success", nullable=False, index=True)
    failure_reason: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class ApiRequestLog(Base):
    """Full API request/response audit log (secrets masked) for Superadmin & Tenant reports."""

    __tablename__ = "api_request_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    path: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    request_body_json: Mapped[dict[str, Any] | list[Any] | str | None] = mapped_column(JSON, nullable=True)
    response_body_json: Mapped[dict[str, Any] | list[Any] | str | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class LeadRecord(Base):
    """Universal AI-analyzed lead, appointment, service, product order, and follow-up tracker."""

    __tablename__ = "lead_records"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    customer_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("customer_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    customer_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    contact_info: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    source_channel: Mapped[str] = mapped_column(String(32), default="web_public", nullable=False)
    intent_type: Mapped[str] = mapped_column(String(64), default="lead", nullable=False, index=True)
    ai_score: Mapped[str] = mapped_column(String(16), default="warm", nullable=False, index=True)
    ai_analysis_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    budget_or_value: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    follow_up_channel: Mapped[str] = mapped_column(String(32), default="whatsapp", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="new", nullable=False, index=True)
    reference_code: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    workflow_stage: Mapped[str] = mapped_column(String(32), default="new", nullable=False, index=True)
    domain_adapter: Mapped[str] = mapped_column(String(32), default="general", nullable=False, index=True)
    amount_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    paid_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    external_ref_id: Mapped[str] = mapped_column(String(120), default="", nullable=False, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    domain_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class AgentScheduleConfig(Base):
    """Per-agent persona, dual-model cost routing, and autonomous background schedule window."""

    __tablename__ = "agent_schedule_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    persona_tone: Mapped[str] = mapped_column(String(64), default="problem_solver", nullable=False)
    persona_goal: Mapped[str] = mapped_column(Text, default="", nullable=False)
    guardrails: Mapped[str] = mapped_column(Text, default="", nullable=False)
    fast_model_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    deep_model_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    short_query_max_words: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    bg_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    schedule_frequency: Mapped[str] = mapped_column(String(32), default="daily", nullable=False)
    active_start_time: Mapped[str] = mapped_column(String(16), default="15:00", nullable=False)
    active_end_time: Mapped[str] = mapped_column(String(16), default="17:00", nullable=False)
    bg_task_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_running: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_runs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_errors: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_actions_per_run: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    daily_cost_cap_inr: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    allowed_tool_names_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    fallback_model_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    heartbeat_interval_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    runner_type: Mapped[str] = mapped_column(String(32), default="internal", nullable=False)
    external_webhook_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    external_secret: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class AgentRunLog(Base):
    """Execution history, actions taken, duration, and errors for autonomous/background agent runs."""

    __tablename__ = "agent_run_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trigger_type: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="success", nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    actions_taken_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error_detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class CostLedgerEntry(Base):
    """Per-turn & per-run model tier cost ledger in INR/USD tracking Fast vs Deep savings."""

    __tablename__ = "cost_ledger_entries"
    __table_args__ = (
        Index("ix_cost_ledger_idem", "idempotency_key"),
        Index("ix_cost_ledger_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    model_tier: Mapped[str] = mapped_column(String(16), default="fast", nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(160), default="mock", nullable=False)
    provider: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    channel: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(24), default="llm", nullable=False, index=True)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    tool_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    actual_cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    baseline_deep_cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    saved_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class AgentDelegationRule(Base):
    """Bounded agent-to-agent task delegation rules from Public Agent to Specialist Task Agents."""

    __tablename__ = "agent_delegation_rules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_trigger: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    max_depth: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PlatformIncident(Base):
    """Deduplicated live operational incidents surfaced on Dashboard until resolved."""

    __tablename__ = "platform_incidents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), default="critical", nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    target_page: Mapped[str] = mapped_column(String(64), default="dashboard", nullable=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False, index=True)
    error_code: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    repro_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    diagnosis_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    fix_options_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    fix_state: Mapped[str] = mapped_column(String(32), default="detected", nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fixed_by: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentRoutine(Base):
    """Recurring scheduled routines per agent (e.g. Daily Standup, Hourly Lead Check)."""

    __tablename__ = "agent_routines"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    interval_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    task_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class McpExecutionLog(Base):
    """Observability & audit log for MCP tool, resource, and prompt invocations."""

    __tablename__ = "mcp_execution_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("mcp_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), default="tool", nullable=False)  # tool | resource | prompt
    target_name: Mapped[str] = mapped_column(String(255), nullable=False)
    input_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    output_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="success", nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class VoiceCallEvent(Base):
    """Per-turn transcript and lifecycle events for Voice calls."""

    __tablename__ = "voice_call_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    call_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("voice_calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    speaker: Mapped[str] = mapped_column(String(16), default="caller", nullable=False)
    transcript: Mapped[str] = mapped_column(Text, default="", nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AgentExecutionRun(Base):
    """Durable multi-step orchestration run supporting dynamic planning, delegation, resume, and Run Replay."""

    __tablename__ = "agent_execution_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    channel: Mapped[str] = mapped_column(String(32), default="api", nullable=False)
    user_request: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str] = mapped_column(String(120), default="general", nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="PENDING", nullable=False, index=True
    )  # PENDING | RUNNING | WAITING_APPROVAL | COMPLETED | FAILED | COMPENSATED
    plan_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    final_response: Mapped[str] = mapped_column(Text, default="", nullable=False)
    total_cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class AgentExecutionStep(Base):
    """Individual durable task checkpoint inside an AgentExecutionRun."""

    __tablename__ = "agent_execution_steps"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_execution_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_key: Mapped[str] = mapped_column(String(64), nullable=False)
    step_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    assigned_agent_slug: Mapped[str] = mapped_column(String(120), default="default", nullable=False)
    tool_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    parallel_group: Mapped[str | None] = mapped_column(String(64), nullable=True)
    depends_on_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="PENDING", nullable=False
    )  # PENDING | RUNNING | WAITING_APPROVAL | COMPLETED | FAILED | COMPENSATED
    input_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    output_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    selection_reason: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    failure_class: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ChannelOutbox(Base):
    """Transactional outbox for reliable WhatsApp/Voice/Web outbound delivery and retries."""

    __tablename__ = "channel_outbox"
    __table_args__ = (Index("ix_outbox_status_retry", "status", "next_retry_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    recipient: Mapped[str] = mapped_column(String(255), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ToolIdempotencyRecord(Base):
    """Durable multi-worker PostgreSQL idempotency store for mutating tool executions."""

    __tablename__ = "tool_idempotency_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tool_id", "idempotency_key", name="uq_tool_idem_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("api_tools.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="RUNNING", nullable=False)  # RUNNING | SUCCEEDED | FAILED | UNKNOWN
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_json: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class BusinessBlueprintRecord(Base):
    """Versioned structured understanding of a tenant's business (Business Brain v2)."""

    __tablename__ = "business_blueprints"
    __table_args__ = (
        UniqueConstraint("tenant_id", "version", name="uq_tenant_blueprint_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    blueprint_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    evidence_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    overall_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SetupPlan(Base):
    """Versioned setup plan compiled from a BusinessBlueprint."""

    __tablename__ = "setup_plans"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    blueprint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("business_blueprints.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    parent_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("setup_plans.id", ondelete="SET NULL"), nullable=True
    )
    base_blueprint_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(24), default="copilot", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class SetupAction(Base):
    """Individual checkpointed, resumable, and reversibility-classified setup action."""

    __tablename__ = "setup_actions"
    __table_args__ = (
        UniqueConstraint("plan_id", "key", name="uq_plan_action_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("setup_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    layer: Mapped[str] = mapped_column(String(32), default="platform", nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    why: Mapped[str] = mapped_column(Text, default="", nullable=False)
    effect_class: Mapped[str] = mapped_column(String(32), default="write", nullable=False)
    reversibility: Mapped[str] = mapped_column(String(24), default="reversible", nullable=False)
    risk: Mapped[str] = mapped_column(String(24), default="review", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), default="", nullable=False, index=True)
    depends_on_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    applied_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    undo_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    compensation_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    applied_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TenantSetupLock(Base):
    """Per-tenant execution lock preventing concurrent conflicting setup plan runs."""

    __tablename__ = "tenant_setup_locks"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    holder: Mapped[str] = mapped_column(String(120), nullable=False)
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SetupQuestionRecord(Base):
    """Targeted setup questions replacing manual configuration forms."""

    __tablename__ = "setup_questions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("setup_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), default="text", nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    options_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    affects_actions_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    answer_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CapabilityMatrixEntry(Base):
    """Resolved per-capability backing and mode powering the Capability Honesty Contract."""

    __tablename__ = "capability_matrix"
    __table_args__ = (
        UniqueConstraint("tenant_id", "capability_key", name="uq_tenant_capability_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    blueprint_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("business_blueprints.id", ondelete="SET NULL"), nullable=True
    )
    capability_key: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    mode: Mapped[str] = mapped_column(String(24), default="unavailable", nullable=False)
    backing_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    missing_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class KnowledgeGap(Base):
    """Unanswered or low-confidence customer questions captured for 1-click KB learning."""

    __tablename__ = "knowledge_gaps"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_key: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    sample_conversation_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    source_reason: Mapped[str] = mapped_column(String(48), default="low_confidence", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="new", nullable=False, index=True)
    draft_answer: Mapped[str] = mapped_column(Text, default="", nullable=False)
    requires_owner_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    resolved_document_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ConversationFeedback(Base):
    """Smart, contextual post-chat rating and feedback tied to a single conversation session."""

    __tablename__ = "conversation_feedback"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    customer_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("customer_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_user_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    prompt_question: Mapped[str] = mapped_column(Text, default="", nullable=False)
    selected_tags_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    topic_label: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    sentiment: Mapped[str] = mapped_column(String(24), default="neutral", nullable=False)
    conversation_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class MeteredInvoice(Base):
    """Durable monthly metered subscription & token-overage invoice generated from CostLedgerEntry."""

    __tablename__ = "metered_invoices"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invoice_number: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    plan_name: Mapped[str] = mapped_column(String(32), default="starter", nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    included_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    overage_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    base_amount_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    overage_amount_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tax_amount_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_amount_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    line_items_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="issued", nullable=False, index=True)
    payment_ref: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TenantEmailConfig(Base):
    """Per-tenant multi-sender Business Email configuration (exactly one active default per tenant)."""

    __tablename__ = "tenant_email_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="custom_smtp", nullable=False)
    from_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    from_email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    reply_to_email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    smtp_host: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, default=587, nullable=False)
    smtp_username: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    use_tls: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    vault_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="SET NULL"), nullable=True
    )
    admin_alert_emails_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    verification_status: Mapped[str] = mapped_column(String(24), default="unverified", nullable=False)
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class EmailDeliveryLog(Base):
    """Audited per-tenant email dispatch & dedup ledger across events, lifecycle tools, and Copilot."""

    __tablename__ = "email_delivery_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email_config_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tenant_email_configs.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), default="general", nullable=False, index=True)
    recipient_email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    recipient_role: Mapped[str] = mapped_column(String(32), default="customer", nullable=False)
    subject: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    provider_used: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="sent", nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), default="", nullable=False, index=True)
    error_detail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CatalogItem(Base):
    """Industry-agnostic product, service, app, subscription, rate card, or package catalog item."""

    __tablename__ = "catalog_items"
    __table_args__ = (UniqueConstraint("tenant_id", "sku_code", name="uq_catalog_tenant_sku"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_type: Mapped[str] = mapped_column(
        String(32), default="product", nullable=False, index=True
    )  # product | service | app | subscription | rate_card | package
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(80), default="general", nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    base_price_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # e.g. 1800 = 18.00%
    hsn_sac_code: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    stock_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = unlimited/service
    checkout_mode: Mapped[str] = mapped_column(
        String(32), default="quote_first", nullable=False
    )  # instant_pay | quote_first | booking_advance | app_install
    install_url_android: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    install_url_ios: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    attributes_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class BusinessRule(Base):
    """Deterministic per-tenant operational, pricing, zone, discount, and approval rules."""

    __tablename__ = "business_rules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    rule_type: Mapped[str] = mapped_column(
        String(48), nullable=False, index=True
    )  # service_zone | advance_policy | bulk_discount | max_negotiable_discount | working_hours | tax_policy | approval_threshold
    applies_to_item_type: Mapped[str] = mapped_column(String(32), default="all", nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    condition_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    action_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class AgentVersion(Base):
    """Immutable versioned snapshot of an Agent specification for safe test-and-activate rollouts."""

    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_version_num"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="draft", nullable=False, index=True
    )  # draft | tested | active | archived
    domain_adapter: Mapped[str] = mapped_column(String(32), default="general", nullable=False)
    spec_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TenantApiKey(Base):
    """Scoped, revocable API keys for external MCP/A2A clients (Claude, Codex, Antigravity, ERP)."""

    __tablename__ = "tenant_api_keys"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    key_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    role_scope: Mapped[str] = mapped_column(String(32), default="operator", nullable=False)  # read | operator | admin
    scopes_json: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["mcp:read"], nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Quotation(Base):
    """Universal multi-industry itemized Quotation (QT-YYYYMM-SEQ) with versioning & expiry."""

    __tablename__ = "quotations"
    __table_args__ = (UniqueConstraint("tenant_id", "quote_number", name="uq_quotation_tenant_num"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_record_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("lead_records.id", ondelete="SET NULL"), nullable=True, index=True
    )
    customer_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("customer_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    quote_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    domain_adapter: Mapped[str] = mapped_column(String(32), default="general", nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="draft", nullable=False, index=True
    )  # draft | sent | accepted | pending_payment | paid | superseded | expired | cancelled
    customer_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    customer_email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    buyer_state: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    seller_state: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    subtotal_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    discount_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tax_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tax_breakup_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    total_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    advance_due_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terms_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    pdf_file_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("generated_files.id", ondelete="SET NULL"), nullable=True
    )
    payment_link_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("payment_links.id", ondelete="SET NULL"), nullable=True
    )
    sent_channels_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class QuotationLineItem(Base):
    """Normalized line items belonging to a Quotation."""

    __tablename__ = "quotation_line_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    quotation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("quotations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    catalog_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("catalog_items.id", ondelete="SET NULL"), nullable=True
    )
    sku_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    qty: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    unit_price_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    discount_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tax_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    line_total_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    attributes_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class BusinessInvoice(Base):
    """Immutable tenant-to-customer GST/Tax Invoice & Payment Receipt (INV-YYYYMM-SEQ)."""

    __tablename__ = "business_invoices"
    __table_args__ = (UniqueConstraint("tenant_id", "invoice_number", name="uq_business_invoice_tenant_num"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_record_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("lead_records.id", ondelete="SET NULL"), nullable=True, index=True
    )
    quotation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("quotations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    payment_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("payment_transactions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    customer_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("customer_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    invoice_type: Mapped[str] = mapped_column(
        String(24), default="tax_invoice", nullable=False
    )  # tax_invoice | proforma | receipt
    domain_adapter: Mapped[str] = mapped_column(String(32), default="general", nullable=False)
    seller_details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    buyer_details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    line_items_snapshot_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    subtotal_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    discount_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tax_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tax_breakup_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    total_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    paid_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    balance_due_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="paid", nullable=False, index=True
    )  # issued | partially_paid | paid | refunded | void
    pdf_file_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("generated_files.id", ondelete="SET NULL"), nullable=True
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class SocialChannelConfig(Base):
    """Connected social media accounts (Facebook Page, Instagram Business, LinkedIn, X/Twitter) per tenant."""

    __tablename__ = "social_channel_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )  # facebook | instagram | linkedin | x
    account_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    account_external_id: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    page_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    vault_secret_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("secret_vault_entries.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), default="connected", nullable=False)  # connected | disconnected
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class GrowthCampaignLink(Base):
    """Smart App-Install & Product Checkout Router (/go/{code}) with click/lead/sale attribution."""

    __tablename__ = "growth_campaign_links"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    catalog_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("catalog_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    short_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    campaign_type: Mapped[str] = mapped_column(
        String(32), default="product_sell", nullable=False
    )  # product_sell | app_sell | lead_gen | event
    public_agent_slug: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    play_store_url: Mapped[str] = mapped_column(String(600), default="", nullable=False)
    app_store_url: Mapped[str] = mapped_column(String(600), default="", nullable=False)
    web_fallback_url: Mapped[str] = mapped_column(String(600), default="", nullable=False)
    utm_source: Mapped[str] = mapped_column(String(64), default="social", nullable=False)
    utm_medium: Mapped[str] = mapped_column(String(64), default="organic", nullable=False)
    utm_campaign: Mapped[str] = mapped_column(String(96), default="", nullable=False)
    promo_headline: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    promo_cta_label: Mapped[str] = mapped_column(String(80), default="Buy / Get Quote Now", nullable=False)
    clicks_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    android_clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ios_clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    web_clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    leads_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conversions_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    revenue_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class BroadcastOffer(Base):
    """Two-sided marketplace broadcast offer (drivers/technicians/partners) with atomic Redis claim-lock."""

    __tablename__ = "broadcast_offers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_record_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("lead_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("customer_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_identifier: Mapped[str] = mapped_column(String(160), default="", nullable=False, index=True)
    target_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    summary_masked: Mapped[str] = mapped_column(Text, default="", nullable=False)
    customer_payout_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    claim_fee_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    payment_link_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("payment_links.id", ondelete="SET NULL"), nullable=True, index=True
    )
    lock_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        String(32), default="sent", nullable=False, index=True
    )  # sent | locked_pending_fee | fee_paid | expired | cancelled
    unlocked_details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
