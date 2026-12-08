"""Phase 100 (Master Plan Phase 4): Smart /go OS Router, Social Auto-Post, Meta Lead Ads, & BroadcastOffer Claim-Lock."""

import hashlib
import hmac
import json
import uuid

import pytest
from app.growth.service import reset_in_memory_claim_locks
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_growth_smart_router_social_post_lead_ads_and_broadcast_claim_lock(
    client: AsyncClient,
) -> None:
    reset_in_memory_claim_locks()
    suffix = uuid.uuid4().hex[:6]
    tenant_slug = f"growth-co-{suffix}"

    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"Growth Mobility {suffix}",
            "tenant_slug": tenant_slug,
            "full_name": "Growth Owner",
            "email": f"growth-{suffix}@example.com",
            "password": "Password123!",
            "industry": "cab",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Create a public agent so /go/{code} web fallback routes to /chat/{slug}?campaign={code}
    ag_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Growth Sales Agent",
            "slug": f"growth-sales-{suffix}",
            "industry": "cab",
            "system_prompt": "Help customers buy products and book rides.",
            "is_public": True,
        },
    )
    assert ag_res.status_code == 201, ag_res.text
    public_slug = ag_res.json()["public_slug"]

    # Create a catalog item
    cat_res = await client.post(
        "/api/v1/commerce/catalog",
        headers=headers,
        json={
            "sku_code": "APP-PRO-1",
            "name": "RideQuick Mobile App Pro",
            "item_type": "app",
            "base_price_minor": 49900,
            "tax_rate_bps": 1800,
            "description": "Instant booking mobile app with live tracking",
        },
    )
    assert cat_res.status_code == 201, cat_res.text
    catalog_item_id = cat_res.json()["id"]

    # 1. Connect 2 Social Channels (Facebook + Instagram)
    fb = await client.post(
        "/api/v1/growth/social-channels",
        headers=headers,
        json={
            "platform": "facebook",
            "account_name": "Growth Mobility Official",
            "account_external_id": "fb_page_123",
            "access_token": "mock_fb_token_123",
        },
    )
    assert fb.status_code == 201, fb.text
    assert fb.json()["has_token"] is True

    ig = await client.post(
        "/api/v1/growth/social-channels",
        headers=headers,
        json={
            "platform": "instagram",
            "account_name": "@growthmobility",
            "access_token": "mock_ig_token_456",
        },
    )
    assert ig.status_code == 201, ig.text

    # 2. Create Smart /go/{code} App-Sell Campaign Link
    camp_res = await client.post(
        "/api/v1/growth/campaigns",
        headers=headers,
        json={
            "title": "Launch RideQuick App",
            "campaign_type": "app_sell",
            "catalog_item_id": catalog_item_id,
            "public_agent_slug": public_slug,
            "play_store_url": "https://play.google.com/store/apps/details?id=com.growth.ridequick",
            "app_store_url": "https://apps.apple.com/app/id123456789",
            "promo_headline": "Install RideQuick & Get ₹100 Off!",
            "promo_cta_label": "Install / Chat Now",
        },
    )
    assert camp_res.status_code == 201, camp_res.text
    camp_id = camp_res.json()["id"]
    short_code = camp_res.json()["short_code"]

    # 3. Verify /go/{code} OS-based smart routing (Android vs iOS vs Web)
    r_android = await client.get(
        f"/go/{short_code}",
        headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8)"},
        follow_redirects=False,
    )
    assert r_android.status_code == 302
    assert "play.google.com" in r_android.headers["location"]

    r_ios = await client.get(
        f"/go/{short_code}",
        headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"},
        follow_redirects=False,
    )
    assert r_ios.status_code == 302
    assert "apps.apple.com" in r_ios.headers["location"]

    r_web = await client.get(
        f"/go/{short_code}",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0"},
        follow_redirects=False,
    )
    assert r_web.status_code == 302
    assert f"/chat/{public_slug}?" in r_web.headers["location"]
    assert f"campaign={short_code}" in r_web.headers["location"]

    # Verify public campaign banner endpoint for public-chat-web
    banner = await client.get(f"/api/v1/public/campaigns/{short_code}")
    assert banner.status_code == 200, banner.text
    assert banner.json()["catalog_item"]["sku_code"] == "APP-PRO-1"

    # 4. 1-Click Social Auto-Post
    pub = await client.post(
        f"/api/v1/growth/campaigns/{camp_id}/publish-social",
        headers=headers,
        json={"base_url": "https://demo.example.com"},
    )
    assert pub.status_code == 200, pub.text
    assert len(pub.json()["deliveries"]) == 2
    assert f"/go/{short_code}" in pub.json()["post"]["caption"]

    # 5. Meta Lead Ads Webhook Ingestion
    lead_wh = await client.post(
        f"/api/v1/growth/webhooks/meta-leads/{tenant_slug}",
        json={
            "full_name": "Rohit Sharma",
            "phone_number": "+919811112222",
            "email": "rohit@example.com",
            "campaign_code": short_code,
            "age_band": "22-35",
            "ad_name": "Delhi Airport Sedan Promo",
        },
    )
    assert lead_wh.status_code == 200, lead_wh.text
    lead_id = lead_wh.json()["lead_id"]
    assert lead_wh.json()["followup_queued"] is True

    # 6. Two-Sided BroadcastOffer Atomic Claim-Lock + Masked-Until-Paid Unlock
    gw = await client.post(
        "/api/v1/payments/gateways",
        headers=headers,
        json={
            "provider": "razorpay",
            "display_name": "Razorpay Test",
            "mode": "test",
            "is_default": True,
            "credentials": {
                "key_id": "rzp_test_growth",
                "key_secret": "rzp_secret_growth",
                "webhook_secret": "whsec_growth",
            },
        },
    )
    assert gw.status_code in (200, 201), gw.text
    gw_id = gw.json()["id"]

    disp = await client.post(
        "/api/v1/growth/broadcast-offers/dispatch",
        headers=headers,
        json={
            "lead_record_id": lead_id,
            "title": "Delhi IGI Airport -> Noida Sedan (₹1000)",
            "summary_masked": "Pickup: Delhi IGI T3 -> Drop: Noida Sec 62. Pay ₹100 claim fee to unlock passenger contact.",
            "customer_payout_minor": 100000,
            "claim_fee_minor": 10000,
            "currency": "INR",
            "targets": [
                {"target_name": "Driver A", "target_identifier": "+919800000001"},
                {"target_name": "Driver B", "target_identifier": "+919800000002"},
            ],
        },
    )
    assert disp.status_code == 201, disp.text
    offers = disp.json()["offers"]
    assert len(offers) == 2
    offer_a_id = offers[0]["id"]
    offer_b_id = offers[1]["id"]

    # Driver A claims first -> wins atomic lock for 120s
    claim_a = await client.post(f"/api/v1/growth/broadcast-offers/{offer_a_id}/claim", headers=headers)
    assert claim_a.status_code == 200, claim_a.text
    assert claim_a.json()["status"] == "locked_pending_fee"
    assert claim_a.json()["customer_details_masked"] is True
    pay_short_code = claim_a.json()["payment_short_code"]
    assert pay_short_code

    # Before payment, customer details MUST remain masked (None)
    before_pay = await client.get(f"/api/v1/growth/broadcast-offers/{offer_a_id}", headers=headers)
    assert before_pay.status_code == 200
    assert before_pay.json()["unlocked_details"] is None

    # Driver B tries to claim same lead -> MUST fail with 409 Conflict!
    claim_b = await client.post(f"/api/v1/growth/broadcast-offers/{offer_b_id}/claim", headers=headers)
    assert claim_b.status_code == 409, claim_b.text

    # Driver A initiates checkout & signed webhook settles the ₹100 claim fee
    init_pay = await client.post(
        f"/api/v1/payments/checkout/{pay_short_code}/pay",
        json={},
    )
    assert init_pay.status_code == 200, init_pay.text
    order_id = init_pay.json()["provider_order_id"]

    wh_body = json.dumps(
        {
            "event": "payment.captured",
            "status": "captured",
            "provider_order_id": order_id,
            "provider_payment_id": f"pay_{uuid.uuid4().hex[:10]}",
            "amount_minor": 10000,
            "currency": "INR",
        }
    ).encode("utf-8")
    sig = hmac.new(b"whsec_growth", wh_body, hashlib.sha256).hexdigest()
    wh_pay = await client.post(
        f"/webhooks/payments/razorpay/{gw_id}",
        content=wh_body,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig},
    )
    assert wh_pay.status_code == 200, wh_pay.text
    assert wh_pay.json()["status"] == "settled"

    # Now Driver A's offer is fee_paid and full customer details + net ₹900 earnings are UNLOCKED!
    after_pay_a = await client.get(f"/api/v1/growth/broadcast-offers/{offer_a_id}", headers=headers)
    assert after_pay_a.status_code == 200
    assert after_pay_a.json()["status"] == "fee_paid"
    unlocked = after_pay_a.json()["unlocked_details"]
    assert unlocked["customer_name"] == "Rohit Sharma"
    assert unlocked["customer_phone"] == "+919811112222"
    assert unlocked["net_partner_earnings_minor"] == 90000

    # Driver B's sibling offer is automatically expired
    after_pay_b = await client.get(f"/api/v1/growth/broadcast-offers/{offer_b_id}", headers=headers)
    assert after_pay_b.status_code == 200
    assert after_pay_b.json()["status"] == "expired"
    assert after_pay_b.json()["unlocked_details"] is None

    # Verify Growth Analytics funnel reflects clicks, leads, and paid broadcast claim
    analytics = await client.get("/api/v1/growth/analytics", headers=headers)
    assert analytics.status_code == 200, analytics.text
    a_data = analytics.json()
    assert a_data["total_clicks"] == 3
    assert a_data["android_clicks"] == 1
    assert a_data["ios_clicks"] == 1
    assert a_data["web_clicks"] == 1
    assert a_data["total_leads"] == 1
    assert a_data["broadcast_offers_paid"] == 1
