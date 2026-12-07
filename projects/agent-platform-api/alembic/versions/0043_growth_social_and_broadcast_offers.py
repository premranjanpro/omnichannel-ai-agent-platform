"""Phase 4: SocialChannelConfig, GrowthCampaignLink, BroadcastOffer + RLS.

Revision ID: 0043_growth_broadcast_offers
Revises: 0042_quotations_invoices
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0043_growth_broadcast_offers"
down_revision = "0042_quotations_invoices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "social_channel_configs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("account_name", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("account_external_id", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("page_url", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("vault_secret_id", sa.Uuid(), sa.ForeignKey("secret_vault_entries.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="connected"),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_social_channel_configs_tenant_id", "social_channel_configs", ["tenant_id"])
    op.create_index("ix_social_channel_configs_platform", "social_channel_configs", ["platform"])

    op.create_table(
        "growth_campaign_links",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("catalog_item_id", sa.Uuid(), sa.ForeignKey("catalog_items.id", ondelete="SET NULL"), nullable=True),
        sa.Column("agent_id", sa.Uuid(), sa.ForeignKey("agents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("short_code", sa.String(length=32), nullable=False, unique=True),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("campaign_type", sa.String(length=32), nullable=False, server_default="product_sell"),
        sa.Column("public_agent_slug", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("play_store_url", sa.String(length=600), nullable=False, server_default=""),
        sa.Column("app_store_url", sa.String(length=600), nullable=False, server_default=""),
        sa.Column("web_fallback_url", sa.String(length=600), nullable=False, server_default=""),
        sa.Column("utm_source", sa.String(length=64), nullable=False, server_default="social"),
        sa.Column("utm_medium", sa.String(length=64), nullable=False, server_default="organic"),
        sa.Column("utm_campaign", sa.String(length=96), nullable=False, server_default=""),
        sa.Column("promo_headline", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("promo_cta_label", sa.String(length=80), nullable=False, server_default="Buy / Get Quote Now"),
        sa.Column("clicks_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("android_clicks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ios_clicks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("web_clicks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("leads_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conversions_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("revenue_minor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_growth_campaign_links_tenant_id", "growth_campaign_links", ["tenant_id"])
    op.create_index("ix_growth_campaign_links_catalog_item_id", "growth_campaign_links", ["catalog_item_id"])
    op.create_index("ix_growth_campaign_links_agent_id", "growth_campaign_links", ["agent_id"])
    op.create_index("ix_growth_campaign_links_short_code", "growth_campaign_links", ["short_code"], unique=True)

    op.create_table(
        "broadcast_offers",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_record_id", sa.Uuid(), sa.ForeignKey("lead_records.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_profile_id", sa.Uuid(), sa.ForeignKey("customer_profiles.id", ondelete="SET NULL"), nullable=True),
        sa.Column("target_identifier", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("target_name", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("title", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("summary_masked", sa.Text(), nullable=False, server_default=""),
        sa.Column("customer_payout_minor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("claim_fee_minor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
        sa.Column("payment_link_id", sa.Uuid(), sa.ForeignKey("payment_links.id", ondelete="SET NULL"), nullable=True),
        sa.Column("lock_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="sent"),
        sa.Column("unlocked_details_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_broadcast_offers_tenant_id", "broadcast_offers", ["tenant_id"])
    op.create_index("ix_broadcast_offers_lead_record_id", "broadcast_offers", ["lead_record_id"])
    op.create_index("ix_broadcast_offers_target_profile_id", "broadcast_offers", ["target_profile_id"])
    op.create_index("ix_broadcast_offers_target_identifier", "broadcast_offers", ["target_identifier"])
    op.create_index("ix_broadcast_offers_payment_link_id", "broadcast_offers", ["payment_link_id"])
    op.create_index("ix_broadcast_offers_lock_expires_at", "broadcast_offers", ["lock_expires_at"])
    op.create_index("ix_broadcast_offers_status", "broadcast_offers", ["status"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in ("social_channel_configs", "growth_campaign_links", "broadcast_offers"):
            op.execute(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY;')
            op.execute(f'DROP POLICY IF EXISTS "{tbl}_tenant_isolation" ON "{tbl}";')
            op.execute(
                f'CREATE POLICY "{tbl}_tenant_isolation" ON "{tbl}" '
                f"USING (current_setting('app.current_tenant_id', true) IS NULL "
                f"OR current_setting('app.current_tenant_id', true) = '' "
                f"OR current_setting('app.current_tenant_id', true) = 'superuser' "
                f"OR tenant_id::text = current_setting('app.current_tenant_id', true));"
            )


def downgrade() -> None:
    op.drop_table("broadcast_offers")
    op.drop_table("growth_campaign_links")
    op.drop_table("social_channel_configs")
