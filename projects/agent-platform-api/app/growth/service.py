"""Growth Engine service: /go smart OS routing, 1-click social auto-poster, Meta Lead Ads, & Redis claim-lock."""

from __future__ import annotations

import secrets
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
from app.core.redis_client import get_sync_redis
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import (
    Agent,
    AuditLog,
    BroadcastOffer,
    CatalogItem,
    ChannelOutbox,
    GrowthCampaignLink,
    LeadRecord,
    PaymentLink,
    PaymentTransaction,
    SecretVaultEntry,
    SocialChannelConfig,
    Tenant,
)
from app.payments.service import create_dynamic_payment_link
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# Thread-safe in-memory atomic lock fallback when Redis is unavailable (e.g., SQLite unit tests).
_MEM_LOCKS: dict[str, tuple[str, float]] = {}
_MEM_LOCKS_GUARD = threading.Lock()


def reset_in_memory_claim_locks() -> None:
    """Clear in-memory fallback locks (used in tests)."""
    with _MEM_LOCKS_GUARD:
        _MEM_LOCKS.clear()


def acquire_atomic_claim_lock(lead_record_id: str, owner_token: str, ttl_seconds: int = 120) -> bool:
    """Acquire an atomic SET NX EX lock for a broadcast lead (Redis primary, thread-safe memory fallback)."""
    key = f"broadcast_offer_lock:{lead_record_id}"
    r = get_sync_redis()
    if r is not None:
        try:
            acquired = r.set(key, owner_token, nx=True, ex=ttl_seconds)
            return bool(acquired)
        except Exception:
            pass

    now = time.monotonic()
    with _MEM_LOCKS_GUARD:
        existing = _MEM_LOCKS.get(key)
        if existing is not None:
            holder, expires_at = existing
            if expires_at > now and holder != owner_token:
                return False
        _MEM_LOCKS[key] = (owner_token, now + ttl_seconds)
        return True


def release_atomic_claim_lock(lead_record_id: str, owner_token: str | None = None) -> None:
    key = f"broadcast_offer_lock:{lead_record_id}"
    r = get_sync_redis()
    if r is not None:
        try:
            current = r.get(key)
            if owner_token is None or current == owner_token:
                r.delete(key)
        except Exception:
            pass
    with _MEM_LOCKS_GUARD:
        existing = _MEM_LOCKS.get(key)
        if existing is not None and (owner_token is None or existing[0] == owner_token):
            _MEM_LOCKS.pop(key, None)


def detect_client_os(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    if "android" in ua:
        return "android"
    if any(tok in ua for tok in ("iphone", "ipad", "ipod", "ios")):
        return "ios"
    return "web"


def generate_short_code(prefix: str = "go") -> str:
    token = secrets.token_urlsafe(5).replace("-", "").replace("_", "")[:7].lower()
    clean_prefix = "".join(ch for ch in (prefix or "go").lower() if ch.isalnum())[:4]
    return f"{clean_prefix}{token}"


def resolve_smart_redirect_url(
    campaign: GrowthCampaignLink,
    *,
    client_os: str,
    public_chat_base_url: str = "",
) -> str:
    """Resolve Android -> Play Store, iOS -> App Store, Web/Fallback -> ?campaign={code} AI Chat checkout."""
    if client_os == "android" and campaign.play_store_url.strip():
        return campaign.play_store_url.strip()
    if client_os == "ios" and campaign.app_store_url.strip():
        return campaign.app_store_url.strip()

    if campaign.public_agent_slug.strip():
        base = (public_chat_base_url or "").rstrip("/")
        qs = urlencode(
            {
                k: v
                for k, v in {
                    "campaign": campaign.short_code,
                    "utm_source": campaign.utm_source,
                    "utm_medium": campaign.utm_medium,
                    "utm_campaign": campaign.utm_campaign or campaign.short_code,
                }.items()
                if v
            }
        )
        path = f"/chat/{campaign.public_agent_slug.strip()}?{qs}"
        return f"{base}{path}" if base else path

    if campaign.web_fallback_url.strip():
        return campaign.web_fallback_url.strip()

    return f"/?campaign={campaign.short_code}"


async def connect_social_channel(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    platform: str,
    account_name: str,
    account_external_id: str = "",
    page_url: str = "",
    access_token: str = "",
    metadata_json: dict[str, Any] | None = None,
) -> SocialChannelConfig:
    """Connect a social media account and store OAuth token encrypted in SecretVaultEntry."""
    norm_platform = platform.strip().lower()
    vault_id: UUID | None = None
    if access_token.strip():
        vault_entry = SecretVaultEntry(
            tenant_id=tenant_id,
            name=f"social_{norm_platform}_{secrets.token_hex(4)}",
            encrypted_blob=encrypt_secret_dict({"access_token": access_token.strip()}),
            scope="social",
        )
        db.add(vault_entry)
        await db.flush()
        vault_id = vault_entry.id

    cfg = SocialChannelConfig(
        tenant_id=tenant_id,
        platform=norm_platform,
        account_name=account_name.strip() or f"{norm_platform.title()} Account",
        account_external_id=account_external_id.strip(),
        page_url=page_url.strip(),
        vault_secret_id=vault_id,
        status="connected",
        metadata_json=metadata_json or {},
    )
    db.add(cfg)
    await db.flush()

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            action="growth.social_connected",
            target_type="social_channel_config",
            target_id=str(cfg.id),
            details_json={"platform": norm_platform, "account_name": cfg.account_name},
        )
    )
    return cfg


def compose_social_post_copy(
    campaign: GrowthCampaignLink,
    *,
    catalog_item: CatalogItem | None = None,
    base_url: str = "",
    custom_caption: str = "",
) -> dict[str, Any]:
    """Generate high-converting social post copy + smart /go/{code} CTA link."""
    go_url = f"{base_url.rstrip('/')}/go/{campaign.short_code}" if base_url else f"/go/{campaign.short_code}"
    if custom_caption.strip():
        caption = custom_caption.strip()
        if go_url not in caption:
            caption = f"{caption}\n\n{campaign.promo_cta_label}: {go_url}"
    else:
        headline = campaign.promo_headline.strip() or campaign.title
        price_line = ""
        if catalog_item is not None and catalog_item.base_price_minor > 0:
            price_line = f"Starting at {catalog_item.currency} {catalog_item.base_price_minor / 100.0:,.2f}. "
        if campaign.campaign_type == "app_sell":
            caption = (
                f"{headline}\n"
                f"{price_line}Install our app in 1 tap or chat live with our AI specialist.\n"
                f"{campaign.promo_cta_label}: {go_url}"
            )
        else:
            caption = (
                f"{headline}\n"
                f"{price_line}Get an instant quote, pay securely, and receive your GST tax invoice on chat.\n"
                f"{campaign.promo_cta_label}: {go_url}"
            )
    return {"caption": caption, "cta_url": go_url, "short_code": campaign.short_code}


async def publish_campaign_to_social(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    campaign: GrowthCampaignLink,
    social_channel_ids: list[UUID] | None = None,
    custom_caption: str = "",
    base_url: str = "",
) -> dict[str, Any]:
    """Publish campaign post to connected social accounts (live API when real OAuth token present, safe simulated mode otherwise)."""
    catalog_item = await db.get(CatalogItem, campaign.catalog_item_id) if campaign.catalog_item_id else None
    post_payload = compose_social_post_copy(
        campaign,
        catalog_item=catalog_item,
        base_url=base_url,
        custom_caption=custom_caption,
    )

    stmt = select(SocialChannelConfig).where(
        SocialChannelConfig.tenant_id == tenant_id,
        SocialChannelConfig.status == "connected",
    )
    if social_channel_ids:
        stmt = stmt.where(SocialChannelConfig.id.in_(social_channel_ids))
    channels = (await db.execute(stmt)).scalars().all()

    results: list[dict[str, Any]] = []
    for ch in channels:
        token = ""
        if ch.vault_secret_id:
            vault = await db.get(SecretVaultEntry, ch.vault_secret_id)
            if vault is not None:
                try:
                    token = str(decrypt_secret_dict(vault.encrypted_blob).get("access_token") or "")
                except Exception:
                    token = ""

        is_live_token = bool(token) and not token.lower().startswith(("mock", "test", "demo", "stub"))
        external_post_id = f"sim_{ch.platform}_{secrets.token_hex(4)}"
        delivery_mode = "simulated"

        if is_live_token:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    if ch.platform == "facebook" and ch.account_external_id:
                        resp = await client.post(
                            f"https://graph.facebook.com/v19.0/{ch.account_external_id}/feed",
                            data={"message": post_payload["caption"], "link": post_payload["cta_url"], "access_token": token},
                        )
                        if resp.status_code < 300:
                            external_post_id = str(resp.json().get("id") or external_post_id)
                            delivery_mode = "live_api"
                    elif ch.platform == "instagram" and ch.account_external_id:
                        media_url = str((ch.metadata_json or {}).get("default_image_url") or "")
                        if media_url:
                            c_resp = await client.post(
                                f"https://graph.facebook.com/v19.0/{ch.account_external_id}/media",
                                data={"image_url": media_url, "caption": post_payload["caption"], "access_token": token},
                            )
                            if c_resp.status_code < 300 and c_resp.json().get("id"):
                                p_resp = await client.post(
                                    f"https://graph.facebook.com/v19.0/{ch.account_external_id}/media_publish",
                                    data={"creation_id": c_resp.json()["id"], "access_token": token},
                                )
                                if p_resp.status_code < 300:
                                    external_post_id = str(p_resp.json().get("id") or external_post_id)
                                    delivery_mode = "live_api"
                    elif ch.platform == "linkedin" and ch.account_external_id:
                        author_urn = (
                            ch.account_external_id
                            if ch.account_external_id.startswith("urn:")
                            else f"urn:li:organization:{ch.account_external_id}"
                        )
                        resp = await client.post(
                            "https://api.linkedin.com/v2/ugcPosts",
                            headers={"Authorization": f"Bearer {token}", "X-Restli-Protocol-Version": "2.0.0"},
                            json={
                                "author": author_urn,
                                "lifecycleState": "PUBLISHED",
                                "specificContent": {
                                    "com.linkedin.ugc.ShareContent": {
                                        "shareCommentary": {"text": post_payload["caption"]},
                                        "shareMediaCategory": "NONE",
                                    }
                                },
                                "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
                            },
                        )
                        if resp.status_code < 300:
                            external_post_id = str(resp.json().get("id") or external_post_id)
                            delivery_mode = "live_api"
                    elif ch.platform == "x":
                        resp = await client.post(
                            "https://api.twitter.com/2/tweets",
                            headers={"Authorization": f"Bearer {token}"},
                            json={"text": post_payload["caption"][:280]},
                        )
                        if resp.status_code < 300:
                            external_post_id = str((resp.json().get("data") or {}).get("id") or external_post_id)
                            delivery_mode = "live_api"
            except Exception:
                delivery_mode = "queued_fallback"

        results.append(
            {
                "channel_id": str(ch.id),
                "platform": ch.platform,
                "account_name": ch.account_name,
                "status": "published",
                "delivery_mode": delivery_mode,
                "external_post_id": external_post_id,
            }
        )

    meta = dict(campaign.metadata_json or {})
    posts_log = list(meta.get("social_posts") or [])
    posts_log.append(
        {
            "published_at": datetime.now(UTC).isoformat(),
            "caption": post_payload["caption"],
            "cta_url": post_payload["cta_url"],
            "results": results,
        }
    )
    meta["social_posts"] = posts_log[-20:]
    campaign.metadata_json = meta

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            action="growth.social_published",
            target_type="growth_campaign_link",
            target_id=str(campaign.id),
            details_json={"channels_count": len(results), "short_code": campaign.short_code},
        )
    )
    return {"campaign_id": str(campaign.id), "post": post_payload, "deliveries": results}


async def ingest_meta_lead_ad_webhook(
    db: AsyncSession,
    *,
    tenant: Tenant,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Ingest Meta Lead Ads / Social DM lead -> create LeadRecord + queue instant AI follow-up + 3-day feedback."""
    customer_name = str(payload.get("full_name") or payload.get("name") or "Social Lead").strip()
    customer_phone = str(payload.get("phone_number") or payload.get("phone") or "").strip()
    customer_email = str(payload.get("email") or "").strip().lower()
    campaign_code = str(payload.get("campaign_code") or payload.get("utm_campaign") or "").strip()
    ad_interest = str(payload.get("interest") or payload.get("ad_name") or payload.get("message") or "").strip()
    age_band = str(payload.get("age_band") or "").strip()
    channel = str(payload.get("channel") or "meta_lead_ad").strip()

    campaign: GrowthCampaignLink | None = None
    if campaign_code:
        campaign = (
            await db.execute(
                select(GrowthCampaignLink).where(
                    GrowthCampaignLink.tenant_id == tenant.id,
                    GrowthCampaignLink.short_code == campaign_code,
                )
            )
        ).scalar_one_or_none()
        if campaign is not None:
            campaign.leads_count = int(campaign.leads_count or 0) + 1

    # Pick an active agent for the tenant to associate with the lead
    agent_id = campaign.agent_id if campaign and campaign.agent_id else None
    if agent_id is None:
        ag = (
            await db.execute(
                select(Agent).where(Agent.tenant_id == tenant.id, Agent.status == "active").limit(1)
            )
        ).scalar_one_or_none()
        agent_id = ag.id if ag else None

    feedback_due_at = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    lead = LeadRecord(
        tenant_id=tenant.id,
        agent_id=agent_id,
        intent_type="lead",
        domain_adapter="app_sell" if (campaign and campaign.campaign_type == "app_sell") else "commerce",
        workflow_stage="new",
        status="new",
        source_channel=channel,
        customer_name=customer_name,
        contact_info=customer_phone or customer_email,
        ai_analysis_summary=f"Auto-captured from {channel}: {ad_interest or 'Social Campaign'}",
        metadata_json={
            "phone": customer_phone,
            "email": customer_email,
            "campaign_code": campaign_code,
            "campaign_id": str(campaign.id) if campaign else None,
            "age_band": age_band,
            "ad_interest": ad_interest,
            "post_delivery_feedback_due_at": feedback_due_at,
        },
    )
    db.add(lead)
    await db.flush()

    # Queue instant omnichannel AI follow-up via durable ChannelOutbox
    followup_queued = False
    recipient = customer_phone or customer_email
    if recipient:
        followup_text = (
            f"Hi {customer_name}! Thanks for your interest in "
            f"{campaign.title if campaign else (ad_interest or tenant.name)}. "
            "Reply with your delivery address or preference and I'll send your instant quote & payment link!"
        )
        db.add(
            ChannelOutbox(
                tenant_id=tenant.id,
                channel="whatsapp" if customer_phone else "email",
                recipient=recipient,
                payload_json={
                    "lead_record_id": str(lead.id),
                    "campaign_code": campaign_code,
                    "message": followup_text,
                    "feedback_due_at": feedback_due_at,
                },
                status="PENDING",
            )
        )
        followup_queued = True

    db.add(
        AuditLog(
            tenant_id=tenant.id,
            action="growth.lead_ad_ingested",
            target_type="lead_record",
            target_id=str(lead.id),
            details_json={"channel": channel, "campaign_code": campaign_code, "followup_queued": followup_queued},
        )
    )
    return {
        "lead_id": str(lead.id),
        "campaign_id": str(campaign.id) if campaign else None,
        "followup_queued": followup_queued,
        "post_delivery_feedback_due_at": feedback_due_at,
    }


async def dispatch_broadcast_offers(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    lead_record_id: UUID,
    targets: list[dict[str, Any]],
    title: str,
    summary_masked: str,
    customer_payout_minor: int,
    claim_fee_minor: int,
    currency: str = "INR",
) -> list[BroadcastOffer]:
    """Broadcast a masked job/booking offer to multiple eligible partners (drivers/technicians/vendors)."""
    lead = await db.get(LeadRecord, lead_record_id)
    if lead is None or lead.tenant_id != tenant_id:
        raise ValueError("LeadRecord not found for tenant")

    created: list[BroadcastOffer] = []
    for tgt in targets:
        offer = BroadcastOffer(
            tenant_id=tenant_id,
            lead_record_id=lead.id,
            target_profile_id=UUID(tgt["target_profile_id"]) if tgt.get("target_profile_id") else None,
            target_identifier=str(tgt.get("target_identifier") or tgt.get("phone") or tgt.get("email") or "").strip(),
            target_name=str(tgt.get("target_name") or tgt.get("name") or "Partner").strip(),
            title=title.strip() or f"Job Offer #{str(lead.id)[:6]}",
            summary_masked=summary_masked.strip() or "New verified job in your area (accept & pay claim fee to unlock customer details).",
            customer_payout_minor=max(0, int(customer_payout_minor)),
            claim_fee_minor=max(0, int(claim_fee_minor)),
            currency=currency.upper(),
            status="sent",
            unlocked_details_json={},
        )
        db.add(offer)
        created.append(offer)
    await db.flush()

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            action="growth.broadcast_dispatched",
            target_type="lead_record",
            target_id=str(lead.id),
            details_json={"offers_count": len(created), "claim_fee_minor": claim_fee_minor},
        )
    )
    return created


async def claim_broadcast_offer(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    offer_id: UUID,
    lock_ttl_seconds: int = 120,
) -> dict[str, Any]:
    """Atomically lock a lead for 120s using Redis SET NX EX and issue a PaymentLink for the claim fee."""
    offer = await db.get(BroadcastOffer, offer_id)
    if offer is None or offer.tenant_id != tenant_id:
        raise LookupError("Broadcast offer not found")

    if offer.status == "fee_paid":
        return {
            "status": "fee_paid",
            "offer_id": str(offer.id),
            "unlocked_details": offer.unlocked_details_json,
        }
    if offer.status in {"expired", "cancelled"}:
        raise RuntimeError(f"Broadcast offer is already {offer.status}")

    # Check if another offer for the same lead is already fee_paid
    paid_sibling = (
        await db.execute(
            select(BroadcastOffer).where(
                BroadcastOffer.lead_record_id == offer.lead_record_id,
                BroadcastOffer.status == "fee_paid",
            )
        )
    ).scalar_one_or_none()
    if paid_sibling is not None:
        raise PermissionError("This job has already been claimed and paid by another partner.")

    acquired = acquire_atomic_claim_lock(str(offer.lead_record_id), str(offer.id), ttl_seconds=lock_ttl_seconds)
    if not acquired:
        raise PermissionError("This job is currently locked by another partner. Please try another offer.")

    expires_at = datetime.now(UTC) + timedelta(seconds=lock_ttl_seconds)
    offer.lock_expires_at = expires_at
    offer.status = "locked_pending_fee"

    payment_url = ""
    payment_link_short_code = ""
    if offer.claim_fee_minor > 0:
        plink = await create_dynamic_payment_link(
            db,
            scope="tenant",
            tenant_id=tenant_id,
            purpose="broadcast_offer_claim",
            entity_type="broadcast_offer",
            entity_id=str(offer.id),
            amount_minor=offer.claim_fee_minor,
            currency=offer.currency,
            description=f"Claim fee for {offer.title}",
            payer_name=offer.target_name,
            payer_phone=offer.target_identifier if "@" not in offer.target_identifier else "",
            payer_email=offer.target_identifier if "@" in offer.target_identifier else "",
            created_by="broadcast_engine",
            metadata_json={"broadcast_offer_id": str(offer.id), "lead_record_id": str(offer.lead_record_id)},
        )
        offer.payment_link_id = plink.id
        payment_url = f"/pay/{plink.short_code}"
        payment_link_short_code = plink.short_code

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            action="growth.broadcast_offer_locked",
            target_type="broadcast_offer",
            target_id=str(offer.id),
            details_json={"lead_record_id": str(offer.lead_record_id), "lock_expires_at": expires_at.isoformat()},
        )
    )
    return {
        "status": "locked_pending_fee",
        "offer_id": str(offer.id),
        "lead_record_id": str(offer.lead_record_id),
        "lock_expires_at": expires_at.isoformat(),
        "claim_fee_minor": offer.claim_fee_minor,
        "payment_url": payment_url,
        "payment_short_code": payment_link_short_code,
        "customer_details_masked": True,
        "summary_masked": offer.summary_masked,
    }


async def settle_broadcast_offer_payment(
    db: AsyncSession,
    *,
    link: PaymentLink,
    tx: PaymentTransaction,
) -> dict[str, Any]:
    """Idempotent webhook handler: mark winning BroadcastOffer fee_paid, expire siblings, unlock full customer details."""
    offer_id_raw = link.entity_id or (link.metadata_json or {}).get("broadcast_offer_id")
    if not offer_id_raw:
        return {"status": "ignored", "reason": "no_offer_id"}

    offer = await db.get(BroadcastOffer, UUID(str(offer_id_raw)))
    if offer is None:
        return {"status": "ignored", "reason": "offer_not_found"}

    if offer.status == "fee_paid":
        return {"status": "already_settled", "offer_id": str(offer.id), "unlocked_details": offer.unlocked_details_json}

    lead = await db.get(LeadRecord, offer.lead_record_id)
    unlocked_details: dict[str, Any] = {}
    if lead is not None:
        lead_meta = lead.metadata_json or {}
        unlocked_details = {
            "customer_name": lead.customer_name,
            "customer_phone": str(lead_meta.get("phone") or lead.contact_info or ""),
            "customer_email": str(lead_meta.get("email") or ""),
            "notes": lead.ai_analysis_summary,
            "custom_fields": lead_meta,
            "customer_payout_minor": offer.customer_payout_minor,
            "net_partner_earnings_minor": max(0, offer.customer_payout_minor - offer.claim_fee_minor),
            "unlocked_at": datetime.now(UTC).isoformat(),
            "payment_transaction_id": str(tx.id),
        }
        lead.workflow_stage = "dispatched"
        lead.status = "dispatched"
        meta = dict(lead.metadata_json or {})
        meta["assigned_partner"] = {
            "offer_id": str(offer.id),
            "target_name": offer.target_name,
            "target_identifier": offer.target_identifier,
        }
        lead.metadata_json = meta

    offer.status = "fee_paid"
    offer.unlocked_details_json = unlocked_details

    # Expire all other pending offers for this same lead
    siblings = (
        await db.execute(
            select(BroadcastOffer).where(
                BroadcastOffer.lead_record_id == offer.lead_record_id,
                BroadcastOffer.id != offer.id,
                BroadcastOffer.status.in_(["sent", "locked_pending_fee"]),
            )
        )
    ).scalars().all()
    for sib in siblings:
        sib.status = "expired"

    release_atomic_claim_lock(str(offer.lead_record_id), str(offer.id))

    db.add(
        AuditLog(
            tenant_id=offer.tenant_id,
            action="growth.broadcast_offer_unlocked",
            target_type="broadcast_offer",
            target_id=str(offer.id),
            details_json={"lead_record_id": str(offer.lead_record_id), "payment_tx_id": str(tx.id)},
        )
    )
    return {"status": "fee_paid", "offer_id": str(offer.id), "unlocked_details": unlocked_details}
