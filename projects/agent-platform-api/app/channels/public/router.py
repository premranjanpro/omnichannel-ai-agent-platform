from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import jwt
from app.channels.public.customer_auth import (
    create_customer_token,
    customer_otp_store,
    decode_customer_token,
)
from app.channels.voice.livekit_client import _livekit_admin_jwt
from app.core.config import get_settings
from app.core.rate_limit import public_chat_limiter
from app.core.vault import decrypt_secret_dict
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    ApiTool,
    Conversation,
    KnowledgeBase,
    Message,
    SecretVaultEntry,
    Tenant,
    VoiceCall,
    VoiceChannel,
)
from app.database.session import get_db, set_tenant_rls_context
from app.orchestration.runtime import CanonicalMessage, QuotaExceededError, run_agent_turn
from app.realtime.ws_manager import realtime_hub
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/public", tags=["public-chat"])


class PublicChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    session_id: str = Field(default="anon", min_length=1, max_length=120)
    conversation_id: UUID | None = None
    reply_to_message_id: UUID | None = None
    campaign_code: str | None = Field(default=None, max_length=64)


class SendOtpRequest(BaseModel):
    identifier: str = Field(min_length=4, max_length=160)


class VerifyOtpRequest(BaseModel):
    identifier: str = Field(min_length=4, max_length=160)
    otp: str = Field(min_length=4, max_length=10)
    name: str = Field(default="", max_length=120)


class PublicPasswordLoginRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=4, max_length=128)


async def _resolve_public_agent(db: AsyncSession, public_slug: str) -> tuple[Agent, Tenant]:
    res = await db.execute(
        select(Agent, Tenant)
        .join(Tenant, Tenant.id == Agent.tenant_id)
        .where(
            Agent.public_slug == public_slug,
            Agent.is_public.is_(True),
            Agent.status == "active",
        )
    )
    row = res.first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Public agent not found",
        )
    agent, tenant = row
    if tenant.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant is currently unavailable",
        )
    await set_tenant_rls_context(db, tenant_id=tenant.id)
    return agent, tenant


def _build_ui_cards(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for act in actions:
        plugin_id = act.get("plugin_id")
        tool_name = act.get("tool_name")
        res = act.get("result") or {}
        if plugin_id == "google-calendar" and isinstance(res, dict) and res.get("event_id"):
            cards.append(
                {
                    "type": "calendar_event",
                    "title": res.get("summary") or f"Calendar ({tool_name})",
                    "status": res.get("status", "confirmed"),
                    "event_id": res.get("event_id"),
                    "link": res.get("html_link"),
                }
            )
        elif plugin_id == "razorpay-payments" and isinstance(res, dict) and res.get("short_url"):
            cards.append(
                {
                    "type": "payment_link",
                    "title": f"Pay INR {res.get('amount_inr')}",
                    "status": res.get("status", "created"),
                    "link": res.get("short_url"),
                }
            )
        elif isinstance(res, dict) and res.get("quote_number"):
            cards.append(
                {
                    "type": "quotation",
                    "title": f"Quote {res.get('quote_number')} (INR {int(res.get('total_minor', 0)) / 100.0:,.2f})",
                    "status": str(res.get("status", "quoted")),
                    "link": res.get("payment_url") or "",
                    "pdf_url": res.get("pdf_url") or "",
                }
            )
        elif isinstance(res, dict) and res.get("invoice_number"):
            cards.append(
                {
                    "type": "invoice",
                    "title": f"Invoice {res.get('invoice_number')}",
                    "status": str(res.get("status", "paid")),
                    "pdf_url": res.get("pdf_url") or "",
                }
            )
    return cards


def _build_ui_blocks(actions: list[dict[str, Any]], user_message: str) -> list[dict[str, Any]]:
    """Build dynamic generative UI blocks (tables, KPIs, forms, action chips) from tool results."""
    blocks: list[dict[str, Any]] = []
    for act in actions:
        tool_name = str(act.get("tool_name") or "action")
        res = act.get("result")
        if isinstance(res, dict) and res:
            rows = [[str(k).replace("_", " ").title(), str(v)] for k, v in list(res.items())[:8]]
            blocks.append(
                {
                    "type": "table",
                    "title": f"Result: {tool_name.replace('_', ' ').title()}",
                    "columns": ["Field", "Value"],
                    "rows": rows,
                }
            )
            blocks.append(
                {
                    "type": "action_chips",
                    "chips": [
                        {"label": "Schedule Follow-Up", "message": "Schedule a WhatsApp follow-up for this"},
                        {"label": "Get Payment Link", "message": "Send me a payment link for this"},
                    ],
                }
            )
    low = user_message.lower()
    is_lookup_or_followup = any(
        k in low for k in ("email", "send my", "show my", "track", "status", "list", "cancel", "reschedule", "confirmation")
    )
    is_form_or_booking_intent = "form" in low or (
        not is_lookup_or_followup and any(k in low for k in ("book", "appointment", "visit", "quote"))
    )
    if not actions and is_form_or_booking_intent:
        blocks.append(
            {
                "type": "form",
                "title": "Quick Booking & Inquiry Form",
                "submit_label": "Submit Details",
                "fields": [
                    {"name": "name", "label": "Your Name", "type": "text", "placeholder": "e.g. Aarav"},
                    {"name": "contact", "label": "Mobile / Email", "type": "text", "placeholder": "+9198..."},
                    {"name": "details", "label": "Requirement / Preferred Slot", "type": "text", "placeholder": "Tomorrow 11 AM"},
                ],
            }
        )
    return blocks


@router.get("/resolve-host")
async def resolve_public_host(
    host: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """White-label custom domain resolver: map custom_domain -> default public agent."""
    clean_host = host.strip().lower().split(":")[0]
    res = await db.execute(
        select(Agent, Tenant)
        .join(Tenant, Tenant.id == Agent.tenant_id)
        .where(
            Tenant.custom_domain == clean_host,
            Tenant.status == "active",
            Agent.is_public.is_(True),
            Agent.status == "active",
        )
        .limit(1)
    )
    row = res.first()
    if row is None and clean_host in {"localhost", "127.0.0.1"}:
        res2 = await db.execute(
            select(Agent, Tenant)
            .join(Tenant, Tenant.id == Agent.tenant_id)
            .where(Tenant.status == "active", Agent.is_public.is_(True), Agent.status == "active")
            .order_by(Agent.created_at)
            .limit(1)
        )
        row = res2.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Custom domain not mapped")
    agent, tenant = row
    return {
        "public_slug": agent.public_slug,
        "name": agent.name,
        "tenant_name": tenant.name,
        "brand_color": tenant.brand_color,
        "brand_logo_url": tenant.brand_logo_url,
    }


@router.get("/agents/{public_slug}")
async def get_public_agent_info(
    public_slug: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return safe public metadata, tenant's industry default public role, and starter quick-replies."""
    from app.database.models import TenantControlConfig, TenantRole

    agent, tenant = await _resolve_public_agent(db, public_slug)
    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant.id))
    ).scalar_one_or_none()
    default_role = (ctrl.default_public_role if ctrl and ctrl.default_public_role else "customer").strip().lower()
    role_row = (
        await db.execute(
            select(TenantRole).where(
                TenantRole.tenant_id == tenant.id,
                TenantRole.role_key == default_role,
            )
        )
    ).scalar_one_or_none()
    allowed_preview_roles = list({"all", default_role, "customer"})

    kb_names = list(
        (
            await db.execute(
                select(KnowledgeBase.name)
                .join(AgentKnowledgeBase, AgentKnowledgeBase.knowledge_base_id == KnowledgeBase.id)
                .where(
                    AgentKnowledgeBase.agent_id == agent.id,
                    KnowledgeBase.audience_role.in_(allowed_preview_roles),
                )
                .limit(2)
            )
        ).scalars().all()
    )
    tool_descs = list(
        (
            await db.execute(
                select(ApiTool.description)
                .join(AgentTool, AgentTool.tool_id == ApiTool.id)
                .where(
                    AgentTool.agent_id == agent.id,
                    ApiTool.status == "approved",
                    ApiTool.audience_role.in_(allowed_preview_roles),
                )
                .limit(2)
            )
        ).scalars().all()
    )
    quick_replies = [f"Tell me about {n}" for n in kb_names] + [d for d in tool_descs if d]
    if not quick_replies:
        quick_replies = [
            f"How can {agent.name} help me?",
            f"Explore {agent.industry} options & pricing",
        ]
    return {
        "public_slug": agent.public_slug,
        "name": agent.name,
        "industry": agent.industry,
        "tenant_name": tenant.name,
        "tenant_slug": tenant.slug,
        "brand_color": tenant.brand_color,
        "brand_logo_url": tenant.brand_logo_url,
        "default_public_role": default_role,
        "default_public_role_name": role_row.display_name if role_row else default_role.replace("_", " ").title(),
        "quick_replies": quick_replies[:4],
    }


@router.post("/auth/{public_slug}/send-otp")
async def send_customer_otp(
    public_slug: str,
    body: SendOtpRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Issue a 6-digit verification OTP for an end-user on a public agent."""
    agent, tenant = await _resolve_public_agent(db, public_slug)
    ident = body.identifier.strip().lower()
    key = f"{tenant.id}:{agent.public_slug}:{ident}"
    otp = customer_otp_store.issue(key)
    settings = get_settings()
    payload: dict[str, Any] = {
        "status": "otp_sent",
        "identifier": ident,
        "expires_in_seconds": 300,
    }
    if settings.app_env == "development" and settings.dev_otp_bypass:
        payload["dev_otp"] = otp
    return payload


@router.post("/auth/{public_slug}/verify-otp")
async def verify_customer_otp(
    public_slug: str,
    body: VerifyOtpRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Verify OTP (dev demo OTP 1234 allowed only when DEV_OTP_BYPASS=true and non-production)."""
    from app.customers.service import get_or_create_customer_profile

    agent, tenant = await _resolve_public_agent(db, public_slug)
    settings = get_settings()
    ident = body.identifier.strip().lower()
    key = f"{tenant.id}:{agent.public_slug}:{ident}"
    is_demo_otp = (
        settings.app_env != "production"
        and settings.dev_otp_bypass
        and body.otp.strip() == "1234"
    )
    if not is_demo_otp and not customer_otp_store.verify(key, body.otp):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired OTP",
        )
    from app.database.models import TenantControlConfig, TenantRole

    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant.id))
    ).scalar_one_or_none()
    default_role = (ctrl.default_public_role if ctrl and ctrl.default_public_role else "customer").strip().lower()

    profile = await get_or_create_customer_profile(
        db, tenant_id=tenant.id, external_user_id=ident, channel="web_public"
    )
    if not profile.audience_role:
        profile.audience_role = default_role
    if body.name.strip() and (not profile.display_name or profile.display_name == profile.external_user_id):
        profile.display_name = body.name.strip()
    if ident.lstrip("+").isdigit() and not profile.phone:
        profile.phone = ident

    role_row = (
        await db.execute(
            select(TenantRole).where(
                TenantRole.tenant_id == tenant.id,
                TenantRole.role_key == profile.audience_role,
            )
        )
    ).scalar_one_or_none()
    if role_row is not None and not role_row.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role_row.display_name}' is currently deactivated",
        )
    await db.commit()

    canonical_id = profile.external_user_id
    token = create_customer_token(
        tenant_id=tenant.id,
        public_slug=agent.public_slug,
        customer_id=canonical_id,
        role=profile.audience_role,
    )
    return {
        "customer_token": token,
        "verified_identifier": canonical_id,
        "customer_name": profile.display_name or canonical_id,
        "audience_role": profile.audience_role,
        "role_display_name": role_row.display_name if role_row else profile.audience_role.replace("_", " ").title(),
        "role_limits": dict(role_row.limits_json or {}) if role_row else {},
        "token_type": "bearer",
    }


@router.post("/auth/{public_slug}/login")
async def login_customer_password(
    public_slug: str,
    body: PublicPasswordLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Authenticate an existing customer/driver/doctor/student by password & strictly follow their role."""
    from app.core.security import verify_password
    from app.customers.service import canonical_phone_digits
    from app.database.models import CustomerProfile, TenantRole

    agent, tenant = await _resolve_public_agent(db, public_slug)
    ident = body.identifier.strip().lower()
    target_digits = canonical_phone_digits(ident)

    candidates = (
        await db.execute(select(CustomerProfile).where(CustomerProfile.tenant_id == tenant.id))
    ).scalars().all()
    profile: CustomerProfile | None = None
    for cand in candidates:
        if (
            cand.external_user_id.lower() == ident
            or (cand.email and cand.email.lower() == ident)
            or (cand.phone and cand.phone.lower() == ident)
            or (target_digits and len(target_digits) >= 10 and (
                canonical_phone_digits(cand.phone) == target_digits
                or canonical_phone_digits(cand.external_user_id) == target_digits
            ))
        ):
            profile = cand
            break

    if profile is None or not profile.password_hash or not verify_password(body.password, profile.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid mobile/email or password",
        )

    user_role = (profile.audience_role or "customer").strip().lower()
    role_row = (
        await db.execute(
            select(TenantRole).where(
                TenantRole.tenant_id == tenant.id,
                TenantRole.role_key == user_role,
            )
        )
    ).scalar_one_or_none()
    if role_row is not None and not role_row.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role_row.display_name}' is currently deactivated",
        )

    token = create_customer_token(
        tenant_id=tenant.id,
        public_slug=agent.public_slug,
        customer_id=profile.external_user_id,
        role=user_role,
    )
    return {
        "customer_token": token,
        "verified_identifier": profile.external_user_id,
        "customer_name": profile.display_name or profile.external_user_id,
        "audience_role": user_role,
        "role_display_name": role_row.display_name if role_row else user_role.replace("_", " ").title(),
        "role_limits": dict(role_row.limits_json or {}) if role_row else {},
        "token_type": "bearer",
    }


@router.post("/chat/{public_slug}")
async def public_chat(
    public_slug: str,
    body: PublicChatRequest,
    request: Request,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Public chat endpoint supporting anonymous sessions and verified Customer JWTs."""
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{public_slug}:{client_ip}:{body.session_id}"
    if not public_chat_limiter.allow(rate_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending more messages.",
        )

    agent, tenant = await _resolve_public_agent(db, public_slug)

    verified_customer: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        raw_tok = authorization.split(" ", 1)[1].strip()
        try:
            claims = decode_customer_token(raw_tok)
        except (jwt.PyJWTError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid customer token",
            ) from exc
        if claims.get("tenant_id") != str(tenant.id) or claims.get("public_slug") != agent.public_slug:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Customer token does not match this tenant agent",
            )
        verified_customer = str(claims.get("sub"))

    from app.database.models import CustomerProfile, TenantControlConfig

    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant.id))
    ).scalar_one_or_none()
    default_role = ctrl.default_public_role if ctrl else "customer"
    resolved_role = default_role
    lookup_ext_id = verified_customer or body.session_id
    if lookup_ext_id:
        prof = (
            await db.execute(
                select(CustomerProfile).where(
                    CustomerProfile.tenant_id == tenant.id,
                    CustomerProfile.external_user_id == lookup_ext_id,
                )
            )
        ).scalar_one_or_none()
        if prof and prof.audience_role:
            resolved_role = prof.audience_role

    metadata: dict[str, Any] = {"audience_role": resolved_role}
    if verified_customer:
        metadata["verified_customer"] = verified_customer
    clean_camp = (body.campaign_code or "").strip().lower()
    if clean_camp:
        metadata["campaign_code"] = clean_camp
    try:
        res = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=tenant.id,
                agent_id=agent.id,
                text=body.message,
                channel="web_public",
                external_user_id=verified_customer or body.session_id,
                conversation_id=body.conversation_id,
                reply_to_message_id=body.reply_to_message_id,
                metadata=metadata,
            ),
        )
    except QuotaExceededError as exc:
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc)) from exc

    # Attribute web chat campaign session -> LeadRecord + GrowthCampaignLink.leads_count (once per conversation)
    if clean_camp and res.conversation_id:
        from app.database.models import GrowthCampaignLink, LeadRecord

        camp_obj = (
            await db.execute(
                select(GrowthCampaignLink).where(
                    GrowthCampaignLink.tenant_id == tenant.id,
                    GrowthCampaignLink.short_code == clean_camp,
                )
            )
        ).scalar_one_or_none()
        if camp_obj is not None:
            existing_lead = (
                await db.execute(
                    select(LeadRecord).where(
                        LeadRecord.tenant_id == tenant.id,
                        LeadRecord.conversation_id == res.conversation_id,
                    )
                )
            ).scalar_one_or_none()
            if existing_lead is None:
                db.add(
                    LeadRecord(
                        tenant_id=tenant.id,
                        agent_id=agent.id,
                        conversation_id=res.conversation_id,
                        customer_name=verified_customer or f"Web Visitor ({body.session_id[:6]})",
                        contact_info=verified_customer or body.session_id,
                        source_channel="web_campaign",
                        domain_adapter="app_sell" if camp_obj.campaign_type == "app_sell" else "commerce",
                        workflow_stage="new",
                        status="new",
                        ai_analysis_summary=f"Entered chat via campaign /go/{clean_camp}: {camp_obj.title}",
                        metadata_json={"campaign_code": clean_camp, "campaign_id": str(camp_obj.id)},
                    )
                )
                camp_obj.leads_count = int(camp_obj.leads_count or 0) + 1
                await db.commit()
            elif not (existing_lead.metadata_json or {}).get("campaign_code"):
                lm = dict(existing_lead.metadata_json or {})
                lm["campaign_code"] = clean_camp
                lm["campaign_id"] = str(camp_obj.id)
                existing_lead.metadata_json = lm
                await db.commit()

    if not res.paused_for_human and res.reply:
        await realtime_hub.broadcast_to_public(
            agent.public_slug,
            body.session_id,
            {
                "event": "new_message",
                "conversation_id": str(res.conversation_id),
                "message": {
                    "id": str(res.message_id),
                    "role": "assistant",
                    "content": res.reply,
                    "citations": res.citations,
                },
            },
        )

    from app.feedback.service import evaluate_feedback_prompt

    conv_obj = await db.get(Conversation, res.conversation_id)
    feedback_prompt = None
    if conv_obj is not None:
        fp = await evaluate_feedback_prompt(
            db,
            tenant=tenant,
            agent=agent,
            conversation=conv_obj,
            actions_performed=res.actions_performed,
            paused_for_human=res.paused_for_human,
            idle_trigger=False,
        )
        if fp is not None:
            feedback_prompt = fp.model_dump()

    ui_blocks = _build_ui_blocks(res.actions_performed, body.message)
    return {
        "conversation_id": str(res.conversation_id),
        "message_id": str(res.message_id),
        "reply": res.reply,
        "citations": res.citations,
        "rag_confidence": res.rag_confidence,
        "rag_low_confidence": res.rag_low_confidence,
        "flow_step": res.flow_state,
        "actions_performed": res.actions_performed,
        "ui_cards": _build_ui_cards(res.actions_performed),
        "ui_blocks": ui_blocks,
        "verified_customer": verified_customer,
        "audience_role": resolved_role,
        "paused_for_human": res.paused_for_human,
        "feedback_prompt": feedback_prompt,
    }


class PublicFeedbackSubmitRequest(BaseModel):
    conversation_id: UUID
    session_id: str = Field(default="anon", min_length=1, max_length=120)
    rating: int | None = Field(default=None, ge=1, le=5)
    selected_tags: list[str] = Field(default_factory=list)
    comment: str = Field(default="", max_length=1000)
    dismissed: bool = False
    prompt_question: str = Field(default="", max_length=300)
    topic_label: str = Field(default="general", max_length=64)


def _resolve_public_ext_id(
    session_id: str,
    authorization: str | None,
    tenant_id: UUID,
) -> str:
    ext_id = session_id
    if authorization and authorization.lower().startswith("bearer "):
        raw_tok = authorization.split(" ", 1)[1].strip()
        try:
            claims = decode_customer_token(raw_tok)
            if claims.get("tenant_id") == str(tenant_id) and claims.get("sub"):
                ext_id = str(claims["sub"])
        except Exception:
            pass
    return ext_id


@router.get("/chat/{public_slug}/feedback-prompt")
async def get_public_feedback_prompt(
    public_slug: str,
    conversation_id: UUID = Query(...),
    session_id: str = Query(default="anon", min_length=1, max_length=120),
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Idle-trigger check: returns a contextual feedback prompt only if the session resolved cleanly."""
    from app.feedback.service import evaluate_feedback_prompt

    agent, tenant = await _resolve_public_agent(db, public_slug)
    ext_id = _resolve_public_ext_id(session_id, authorization, tenant.id)
    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.tenant_id == tenant.id,
                Conversation.agent_id == agent.id,
                Conversation.external_user_id == ext_id,
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        return {"feedback_prompt": None}
    fp = await evaluate_feedback_prompt(
        db,
        tenant=tenant,
        agent=agent,
        conversation=conv,
        actions_performed=[],
        paused_for_human=(conv.status in {"human_assigned", "human_takeover"}),
        idle_trigger=True,
    )
    return {"feedback_prompt": fp.model_dump() if fp else None}


@router.post("/chat/{public_slug}/feedback")
async def submit_public_feedback(
    public_slug: str,
    body: PublicFeedbackSubmitRequest,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Submit or dismiss post-chat contextual rating & feedback for a public session."""
    from app.feedback.service import submit_conversation_feedback

    agent, tenant = await _resolve_public_agent(db, public_slug)
    ext_id = _resolve_public_ext_id(body.session_id, authorization, tenant.id)
    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == body.conversation_id,
                Conversation.tenant_id == tenant.id,
                Conversation.agent_id == agent.id,
                Conversation.external_user_id == ext_id,
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    fb = await submit_conversation_feedback(
        db,
        tenant_id=tenant.id,
        agent_id=agent.id,
        conversation=conv,
        rating=body.rating,
        selected_tags=body.selected_tags,
        comment=body.comment,
        dismissed=body.dismissed,
        prompt_question=body.prompt_question,
        topic_label=body.topic_label,
    )
    return {
        "status": "dismissed" if fb.dismissed else "submitted",
        "conversation_id": str(conv.id),
        "rating": fb.rating,
        "selected_tags": fb.selected_tags_json or [],
        "sentiment": fb.sentiment,
    }


@router.get("/chat/{public_slug}/sessions")
async def list_public_customer_sessions(
    public_slug: str,
    session_id: str = Query(default="anon", min_length=1, max_length=120),
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List all past and current chat sessions (with summary & rating) for a returning customer."""
    from app.feedback.service import get_customer_session_journey

    agent, tenant = await _resolve_public_agent(db, public_slug)
    ext_id = _resolve_public_ext_id(session_id, authorization, tenant.id)
    journey = await get_customer_session_journey(db, tenant_id=tenant.id, external_user_id=ext_id)
    # Scope to sessions with this public agent
    agent_sessions = [s for s in journey["sessions"] if s["agent_id"] == str(agent.id)]
    return {
        "customer_name": journey["customer_name"],
        "total_sessions": len(agent_sessions),
        "sessions": agent_sessions,
    }


class NewPublicSessionRequest(BaseModel):
    session_id: str = Field(default="anon", min_length=1, max_length=120)


@router.post("/chat/{public_slug}/sessions/new")
async def start_new_public_session(
    public_slug: str,
    body: NewPublicSessionRequest,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Start a fresh chat session for a returning customer while preserving all past sessions."""
    from sqlalchemy import func as sa_func

    agent, tenant = await _resolve_public_agent(db, public_slug)
    ext_id = _resolve_public_ext_id(body.session_id, authorization, tenant.id)
    prev_count = int(
        (
            await db.execute(
                select(sa_func.count(Conversation.id)).where(
                    Conversation.tenant_id == tenant.id,
                    Conversation.agent_id == agent.id,
                    Conversation.external_user_id == ext_id,
                )
            )
        ).scalar_one()
        or 0
    )
    new_conv = Conversation(
        tenant_id=tenant.id,
        agent_id=agent.id,
        channel="web_public",
        external_user_id=ext_id,
        title=f"Session #{prev_count + 1}",
        session_number=prev_count + 1,
        status="ai_active",
        feedback_state="none",
    )
    db.add(new_conv)
    await db.commit()
    await db.refresh(new_conv)
    return {
        "conversation_id": str(new_conv.id),
        "session_number": new_conv.session_number,
        "created_at": new_conv.created_at.isoformat(),
    }


@router.get("/chat/{public_slug}/history")
async def get_public_chat_history(
    public_slug: str,
    session_id: str = Query(default="anon", min_length=1, max_length=120),
    conversation_id: UUID | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    before_id: UUID | None = Query(default=None),
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return paginated chat history for a specific session or the customer's latest session."""
    agent, tenant = await _resolve_public_agent(db, public_slug)
    ext_id = _resolve_public_ext_id(session_id, authorization, tenant.id)

    conv_res = await db.execute(
        select(Conversation.id)
        .where(
            Conversation.tenant_id == tenant.id,
            Conversation.agent_id == agent.id,
            Conversation.external_user_id == ext_id,
        )
        .order_by(desc(Conversation.updated_at))
    )
    conv_ids = list(conv_res.scalars().all())
    if not conv_ids:
        return {"conversation_id": None, "messages": [], "has_more": False, "next_before_id": None}

    target_conv_id = conversation_id if (conversation_id and conversation_id in conv_ids) else conv_ids[0]

    stmt = (
        select(Message)
        .where(
            Message.tenant_id == tenant.id,
            Message.conversation_id == target_conv_id,
            Message.content != "__working_memory__",
        )
        .order_by(desc(Message.created_at))
    )
    if before_id is not None:
        anchor = await db.get(Message, before_id)
        if anchor is not None and anchor.tenant_id == tenant.id:
            stmt = stmt.where(Message.created_at < anchor.created_at)

    rows = list((await db.execute(stmt.limit(limit + 1))).scalars().all())
    has_more = len(rows) > limit
    chunk = rows[:limit]
    chunk.reverse()  # chronological order

    messages_out = [
        {
            "id": str(m.id),
            "conversation_id": str(m.conversation_id),
            "role": "user" if m.role == "user" else "assistant",
            "text": m.content,
            "citations": (m.metadata_json or {}).get("citations", []),
            "created_at": m.created_at.isoformat(),
        }
        for m in chunk
    ]
    return {
        "conversation_id": str(target_conv_id),
        "messages": messages_out,
        "has_more": has_more,
        "next_before_id": messages_out[0]["id"] if has_more and messages_out else None,
    }


class PublicCallStartRequest(BaseModel):
    session_id: str = Field(default="anon", min_length=1, max_length=120)


class PublicCallTurnRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=8000)
    session_id: str = Field(default="anon", min_length=1, max_length=120)
    call_id: UUID | None = None
    conversation_id: UUID | None = None


class PublicCallEndRequest(BaseModel):
    call_id: UUID | None = None
    duration_seconds: int = Field(default=0, ge=0)
    transcript_summary: str = Field(default="", max_length=16000)


@router.post("/agents/{public_slug}/call/start")
async def start_public_voice_call(
    public_slug: str,
    body: PublicCallStartRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Start an in-browser AI voice call from the public chat page (LiveKit or Browser Voice fallback)."""
    agent, tenant = await _resolve_public_agent(db, public_slug)
    room_name = f"webcall-{public_slug}-{uuid4().hex[:8]}"

    vc_res = await db.execute(
        select(VoiceChannel).where(
            VoiceChannel.agent_id == agent.id,
            VoiceChannel.tenant_id == tenant.id,
            VoiceChannel.status == "active",
        )
    )
    vc = vc_res.scalar_one_or_none()

    mode = "browser_voice"
    livekit_url = ""
    livekit_token = ""
    call_id: str | None = None

    if vc is not None:
        call = VoiceCall(
            tenant_id=tenant.id,
            voice_channel_id=vc.id,
            agent_id=agent.id,
            room_name=room_name,
            caller_number=body.session_id,
            direction="inbound",
            status="active",
        )
        db.add(call)
        await db.commit()
        await db.refresh(call)
        call_id = str(call.id)

        if vc.livekit_url and not vc.livekit_url.startswith("wss://mock"):
            vault = await db.get(SecretVaultEntry, vc.vault_entry_id)
            secrets = decrypt_secret_dict(vault.encrypted_blob) if vault else {}
            if secrets.get("livekit_api_key") and secrets.get("livekit_api_secret"):
                mode = "livekit"
                livekit_url = vc.livekit_url
                livekit_token = _livekit_admin_jwt(
                    secrets["livekit_api_key"], secrets["livekit_api_secret"], room_name
                )

    return {
        "call_id": call_id,
        "room_name": room_name,
        "mode": mode,
        "livekit_url": livekit_url,
        "livekit_token": livekit_token,
        "greeting": f"Connected to {agent.name}. How can I help you today?",
    }


@router.post("/agents/{public_slug}/call/turn")
async def public_voice_call_turn(
    public_slug: str,
    body: PublicCallTurnRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Process one spoken user turn during a public web voice call."""
    agent, tenant = await _resolve_public_agent(db, public_slug)
    res = await run_agent_turn(
        db,
        CanonicalMessage(
            tenant_id=tenant.id,
            agent_id=agent.id,
            text=body.transcript,
            channel="voice",
            external_user_id=body.session_id,
            conversation_id=body.conversation_id,
            metadata={"source": "public_web_call", "call_id": str(body.call_id) if body.call_id else ""},
        ),
    )
    if body.call_id:
        call = await db.get(VoiceCall, body.call_id)
        if call is not None and call.tenant_id == tenant.id and call.conversation_id is None:
            call.conversation_id = res.conversation_id
            await db.commit()

    return {
        "conversation_id": str(res.conversation_id),
        "reply_text": res.reply,
        "citations": res.citations,
        "paused_for_human": res.paused_for_human,
    }


@router.post("/agents/{public_slug}/call/end")
async def end_public_voice_call(
    public_slug: str,
    body: PublicCallEndRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Finalize a public web voice call and record duration."""
    _, tenant = await _resolve_public_agent(db, public_slug)
    if body.call_id:
        call = await db.get(VoiceCall, body.call_id)
        if call is not None and call.tenant_id == tenant.id:
            call.status = "completed"
            call.duration_seconds = body.duration_seconds
            if body.transcript_summary:
                call.transcript_summary = body.transcript_summary
            call.ended_at = datetime.now(UTC)
            await db.commit()
    return {"status": "completed", "duration_seconds": body.duration_seconds}
