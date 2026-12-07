"""Phase 4 Growth & Broadcast Router: /go/{code}, Social Auto-Post, Meta Lead Ads, & BroadcastOffer Claim-Lock."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_permission
from app.database.models import (
    Agent,
    BroadcastOffer,
    CatalogItem,
    GrowthCampaignLink,
    SocialChannelConfig,
    Tenant,
)
from app.database.session import get_db, set_tenant_rls_context
from app.growth.service import (
    claim_broadcast_offer,
    connect_social_channel,
    detect_client_os,
    dispatch_broadcast_offers,
    generate_short_code,
    ingest_meta_lead_ad_webhook,
    publish_campaign_to_social,
    resolve_smart_redirect_url,
)
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(tags=["growth"])


def _tenant_id(auth: AuthContext) -> UUID:
    if auth.tenant is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Active tenant context required")
    return auth.tenant.id


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------
class SocialChannelConnectRequest(BaseModel):
    platform: str = Field(min_length=1, max_length=32)  # facebook | instagram | linkedin | x
    account_name: str = Field(min_length=1, max_length=160)
    account_external_id: str = Field(default="", max_length=160)
    page_url: str = Field(default="", max_length=500)
    access_token: str = Field(default="", max_length=2000)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class CampaignCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    campaign_type: str = Field(default="product_sell", max_length=32)  # product_sell | app_sell | lead_gen | event
    catalog_item_id: UUID | None = None
    agent_id: UUID | None = None
    public_agent_slug: str = Field(default="", max_length=120)
    play_store_url: str = Field(default="", max_length=600)
    app_store_url: str = Field(default="", max_length=600)
    web_fallback_url: str = Field(default="", max_length=600)
    utm_source: str = Field(default="social", max_length=64)
    utm_medium: str = Field(default="organic", max_length=64)
    utm_campaign: str = Field(default="", max_length=96)
    promo_headline: str = Field(default="", max_length=240)
    promo_cta_label: str = Field(default="Buy / Get Quote Now", max_length=80)
    short_code: str = Field(default="", max_length=32)


class SocialPublishRequest(BaseModel):
    social_channel_ids: list[UUID] = Field(default_factory=list)
    custom_caption: str = Field(default="", max_length=2000)
    base_url: str = Field(default="", max_length=300)


class BroadcastDispatchTarget(BaseModel):
    target_profile_id: str | None = None
    target_identifier: str = Field(min_length=2, max_length=160)
    target_name: str = Field(default="Partner", max_length=160)


class BroadcastDispatchRequest(BaseModel):
    lead_record_id: UUID
    title: str = Field(min_length=1, max_length=200)
    summary_masked: str = Field(default="", max_length=1000)
    customer_payout_minor: int = Field(default=0, ge=0)
    claim_fee_minor: int = Field(default=0, ge=0)
    currency: str = Field(default="INR", max_length=8)
    targets: list[BroadcastDispatchTarget] = Field(min_length=1)


# ---------------------------------------------------------------------------
# 1. Public Smart App-Install & Checkout Router (/go/{code})
# ---------------------------------------------------------------------------
@router.get("/go/{short_code}")
async def smart_campaign_redirect(
    short_code: str,
    request: Request,
    os_override: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Detect Android / iOS / Web, log click attribution, and redirect to Play Store, App Store, or AI Chat checkout."""
    campaign = (
        await db.execute(
            select(GrowthCampaignLink).where(
                GrowthCampaignLink.short_code == short_code,
                GrowthCampaignLink.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign link not found")

    await set_tenant_rls_context(db, tenant_id=campaign.tenant_id)
    ua = request.headers.get("user-agent", "")
    client_os = (os_override or "").strip().lower() or detect_client_os(ua)
    if client_os not in {"android", "ios", "web"}:
        client_os = "web"

    campaign.clicks_count = int(campaign.clicks_count or 0) + 1
    if client_os == "android":
        campaign.android_clicks = int(campaign.android_clicks or 0) + 1
    elif client_os == "ios":
        campaign.ios_clicks = int(campaign.ios_clicks or 0) + 1
    else:
        campaign.web_clicks = int(campaign.web_clicks or 0) + 1
    await db.commit()

    target_url = resolve_smart_redirect_url(campaign, client_os=client_os)
    return RedirectResponse(url=target_url, status_code=status.HTTP_302_FOUND)


@router.get("/api/v1/public/campaigns/{short_code}")
async def get_public_campaign_banner(
    short_code: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return safe public campaign & promoted product/app metadata for public-chat-web ?campaign={code} banner."""
    campaign = (
        await db.execute(
            select(GrowthCampaignLink).where(
                GrowthCampaignLink.short_code == short_code,
                GrowthCampaignLink.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    await set_tenant_rls_context(db, tenant_id=campaign.tenant_id)
    item_data: dict[str, Any] | None = None
    if campaign.catalog_item_id:
        item = await db.get(CatalogItem, campaign.catalog_item_id)
        if item is not None:
            item_data = {
                "id": str(item.id),
                "sku_code": item.sku_code,
                "title": item.name,
                "item_type": item.item_type,
                "base_price_minor": item.base_price_minor,
                "currency": item.currency,
                "summary": item.description,
            }

    return {
        "short_code": campaign.short_code,
        "title": campaign.title,
        "campaign_type": campaign.campaign_type,
        "promo_headline": campaign.promo_headline or campaign.title,
        "promo_cta_label": campaign.promo_cta_label,
        "play_store_url": campaign.play_store_url,
        "app_store_url": campaign.app_store_url,
        "catalog_item": item_data,
    }


# ---------------------------------------------------------------------------
# 2. Meta Lead Ads & Social DM Webhook
# ---------------------------------------------------------------------------
@router.post("/api/v1/growth/webhooks/meta-leads/{tenant_slug}")
async def receive_meta_lead_ad_webhook(
    tenant_slug: str,
    payload: dict[str, Any],
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Receive Meta Lead Ads or Instagram/Facebook DM leads and auto-trigger AI follow-up + 3-day feedback."""
    tenant = (
        await db.execute(select(Tenant).where(Tenant.slug == tenant_slug, Tenant.status == "active"))
    ).scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    await set_tenant_rls_context(db, tenant_id=tenant.id)
    res = await ingest_meta_lead_ad_webhook(db, tenant=tenant, payload=payload)
    await db.commit()
    return {"status": "ingested", **res}


# ---------------------------------------------------------------------------
# 3. Tenant Admin APIs: Social Channels, Campaigns, Analytics
# ---------------------------------------------------------------------------
@router.get("/api/v1/growth/social-channels")
async def list_social_channels(
    auth: AuthContext = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(SocialChannelConfig)
            .where(SocialChannelConfig.tenant_id == _tenant_id(auth))
            .order_by(desc(SocialChannelConfig.created_at))
        )
    ).scalars().all()
    return [
        {
            "id": str(c.id),
            "platform": c.platform,
            "account_name": c.account_name,
            "account_external_id": c.account_external_id,
            "page_url": c.page_url,
            "status": c.status,
            "has_token": c.vault_secret_id is not None,
            "created_at": c.created_at.isoformat(),
        }
        for c in rows
    ]


@router.post("/api/v1/growth/social-channels", status_code=status.HTTP_201_CREATED)
async def create_social_channel(
    body: SocialChannelConnectRequest,
    auth: AuthContext = Depends(require_permission("campaigns", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cfg = await connect_social_channel(
        db,
        tenant_id=_tenant_id(auth),
        platform=body.platform,
        account_name=body.account_name,
        account_external_id=body.account_external_id,
        page_url=body.page_url,
        access_token=body.access_token,
        metadata_json=body.metadata_json,
    )
    await db.commit()
    return {
        "id": str(cfg.id),
        "platform": cfg.platform,
        "account_name": cfg.account_name,
        "status": cfg.status,
        "has_token": cfg.vault_secret_id is not None,
    }


@router.delete("/api/v1/growth/social-channels/{channel_id}")
async def disconnect_social_channel(
    channel_id: UUID,
    auth: AuthContext = Depends(require_permission("campaigns", "delete")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cfg = await db.get(SocialChannelConfig, channel_id)
    if cfg is None or cfg.tenant_id != _tenant_id(auth):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Social channel not found")
    await db.delete(cfg)
    await db.commit()
    return {"status": "deleted", "id": str(channel_id)}


@router.get("/api/v1/growth/campaigns")
async def list_growth_campaigns(
    auth: AuthContext = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(GrowthCampaignLink)
            .where(GrowthCampaignLink.tenant_id == _tenant_id(auth))
            .order_by(desc(GrowthCampaignLink.created_at))
        )
    ).scalars().all()
    return [
        {
            "id": str(c.id),
            "short_code": c.short_code,
            "go_url": f"/go/{c.short_code}",
            "title": c.title,
            "campaign_type": c.campaign_type,
            "catalog_item_id": str(c.catalog_item_id) if c.catalog_item_id else None,
            "public_agent_slug": c.public_agent_slug,
            "play_store_url": c.play_store_url,
            "app_store_url": c.app_store_url,
            "web_fallback_url": c.web_fallback_url,
            "promo_headline": c.promo_headline,
            "promo_cta_label": c.promo_cta_label,
            "clicks_count": c.clicks_count,
            "android_clicks": c.android_clicks,
            "ios_clicks": c.ios_clicks,
            "web_clicks": c.web_clicks,
            "leads_count": c.leads_count,
            "conversions_count": c.conversions_count,
            "revenue_minor": c.revenue_minor,
            "is_active": c.is_active,
            "social_posts": (c.metadata_json or {}).get("social_posts", []),
            "created_at": c.created_at.isoformat(),
        }
        for c in rows
    ]


@router.post("/api/v1/growth/campaigns", status_code=status.HTTP_201_CREATED)
async def create_growth_campaign(
    body: CampaignCreateRequest,
    auth: AuthContext = Depends(require_permission("campaigns", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    slug = body.public_agent_slug.strip()
    agent_id = body.agent_id
    if not slug and agent_id:
        ag = await db.get(Agent, agent_id)
        if ag is not None and ag.tenant_id == _tenant_id(auth):
            slug = ag.public_slug
    if not slug:
        ag = (
            await db.execute(
                select(Agent)
                .where(Agent.tenant_id == _tenant_id(auth), Agent.is_public.is_(True), Agent.status == "active")
                .limit(1)
            )
        ).scalar_one_or_none()
        if ag is not None:
            slug = ag.public_slug
            agent_id = agent_id or ag.id

    code = body.short_code.strip().lower() or generate_short_code(body.campaign_type[:2] or "go")
    existing = (
        await db.execute(select(GrowthCampaignLink).where(GrowthCampaignLink.short_code == code))
    ).scalar_one_or_none()
    if existing is not None:
        code = generate_short_code(body.campaign_type[:2] or "go")

    camp = GrowthCampaignLink(
        tenant_id=_tenant_id(auth),
        catalog_item_id=body.catalog_item_id,
        agent_id=agent_id,
        short_code=code,
        title=body.title.strip(),
        campaign_type=body.campaign_type.strip().lower(),
        public_agent_slug=slug,
        play_store_url=body.play_store_url.strip(),
        app_store_url=body.app_store_url.strip(),
        web_fallback_url=body.web_fallback_url.strip(),
        utm_source=body.utm_source.strip(),
        utm_medium=body.utm_medium.strip(),
        utm_campaign=body.utm_campaign.strip() or code,
        promo_headline=body.promo_headline.strip() or body.title.strip(),
        promo_cta_label=body.promo_cta_label.strip() or "Buy / Get Quote Now",
    )
    db.add(camp)
    await db.commit()
    return {
        "id": str(camp.id),
        "short_code": camp.short_code,
        "go_url": f"/go/{camp.short_code}",
        "chat_checkout_url": f"/chat/{camp.public_agent_slug}?campaign={camp.short_code}" if camp.public_agent_slug else "",
        "title": camp.title,
        "campaign_type": camp.campaign_type,
    }


@router.post("/api/v1/growth/campaigns/{campaign_id}/publish-social")
async def publish_growth_campaign_social(
    campaign_id: UUID,
    body: SocialPublishRequest,
    auth: AuthContext = Depends(require_permission("campaigns", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = await db.get(GrowthCampaignLink, campaign_id)
    if camp is None or camp.tenant_id != _tenant_id(auth):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    res = await publish_campaign_to_social(
        db,
        tenant_id=_tenant_id(auth),
        campaign=camp,
        social_channel_ids=body.social_channel_ids or None,
        custom_caption=body.custom_caption,
        base_url=body.base_url,
    )
    await db.commit()
    return res


@router.get("/api/v1/growth/analytics")
async def get_growth_analytics(
    auth: AuthContext = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    campaigns = (
        await db.execute(select(GrowthCampaignLink).where(GrowthCampaignLink.tenant_id == _tenant_id(auth)))
    ).scalars().all()
    offers = (
        await db.execute(select(BroadcastOffer).where(BroadcastOffer.tenant_id == _tenant_id(auth)))
    ).scalars().all()
    channels = (
        await db.execute(
            select(SocialChannelConfig).where(
                SocialChannelConfig.tenant_id == _tenant_id(auth),
                SocialChannelConfig.status == "connected",
            )
        )
    ).scalars().all()

    return {
        "connected_social_channels": len(channels),
        "total_campaigns": len(campaigns),
        "total_clicks": sum(c.clicks_count for c in campaigns),
        "android_clicks": sum(c.android_clicks for c in campaigns),
        "ios_clicks": sum(c.ios_clicks for c in campaigns),
        "web_clicks": sum(c.web_clicks for c in campaigns),
        "total_leads": sum(c.leads_count for c in campaigns),
        "total_conversions": sum(c.conversions_count for c in campaigns),
        "total_revenue_minor": sum(c.revenue_minor for c in campaigns),
        "broadcast_offers_total": len(offers),
        "broadcast_offers_paid": sum(1 for o in offers if o.status == "fee_paid"),
    }


# ---------------------------------------------------------------------------
# 4. Two-Sided BroadcastOffer Dispatch & Atomic Claim-Lock
# ---------------------------------------------------------------------------
@router.get("/api/v1/growth/broadcast-offers")
async def list_broadcast_offers(
    auth: AuthContext = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(BroadcastOffer)
            .where(BroadcastOffer.tenant_id == _tenant_id(auth))
            .order_by(desc(BroadcastOffer.created_at))
            .limit(100)
        )
    ).scalars().all()
    return [
        {
            "id": str(o.id),
            "lead_record_id": str(o.lead_record_id),
            "target_identifier": o.target_identifier,
            "target_name": o.target_name,
            "title": o.title,
            "summary_masked": o.summary_masked,
            "customer_payout_minor": o.customer_payout_minor,
            "claim_fee_minor": o.claim_fee_minor,
            "currency": o.currency,
            "status": o.status,
            "lock_expires_at": o.lock_expires_at.isoformat() if o.lock_expires_at else None,
            "unlocked_details": o.unlocked_details_json if o.status == "fee_paid" else None,
            "created_at": o.created_at.isoformat(),
        }
        for o in rows
    ]


@router.post("/api/v1/growth/broadcast-offers/dispatch", status_code=status.HTTP_201_CREATED)
async def dispatch_broadcast(
    body: BroadcastDispatchRequest,
    auth: AuthContext = Depends(require_permission("campaigns", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        offers = await dispatch_broadcast_offers(
            db,
            tenant_id=_tenant_id(auth),
            lead_record_id=body.lead_record_id,
            targets=[t.model_dump() for t in body.targets],
            title=body.title,
            summary_masked=body.summary_masked,
            customer_payout_minor=body.customer_payout_minor,
            claim_fee_minor=body.claim_fee_minor,
            currency=body.currency,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await db.commit()
    return {
        "status": "dispatched",
        "offers": [
            {
                "id": str(o.id),
                "target_name": o.target_name,
                "target_identifier": o.target_identifier,
                "status": o.status,
                "summary_masked": o.summary_masked,
                "claim_fee_minor": o.claim_fee_minor,
            }
            for o in offers
        ],
    }


@router.post("/api/v1/growth/broadcast-offers/{offer_id}/claim")
async def claim_broadcast_offer_endpoint(
    offer_id: UUID,
    auth: AuthContext = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Acquire 120s atomic Redis lock for a partner and return claim-fee PaymentLink (customer details stay masked!)."""
    try:
        res = await claim_broadcast_offer(db, tenant_id=_tenant_id(auth), offer_id=offer_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await db.commit()
    return res


@router.get("/api/v1/growth/broadcast-offers/{offer_id}")
async def get_broadcast_offer_detail(
    offer_id: UUID,
    auth: AuthContext = Depends(require_permission("campaigns", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return offer status; customer details are ONLY returned when status == 'fee_paid'."""
    offer = await db.get(BroadcastOffer, offer_id)
    if offer is None or offer.tenant_id != _tenant_id(auth):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Broadcast offer not found")
    return {
        "id": str(offer.id),
        "lead_record_id": str(offer.lead_record_id),
        "target_name": offer.target_name,
        "title": offer.title,
        "summary_masked": offer.summary_masked,
        "customer_payout_minor": offer.customer_payout_minor,
        "claim_fee_minor": offer.claim_fee_minor,
        "status": offer.status,
        "lock_expires_at": offer.lock_expires_at.isoformat() if offer.lock_expires_at else None,
        "unlocked_details": offer.unlocked_details_json if offer.status == "fee_paid" else None,
    }
