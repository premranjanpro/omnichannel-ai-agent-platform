"""Phase 7 Voice & LiveKit SIP channels and calls

Revision ID: 0007_phase7_voice_livekit
Revises: 0006_phase6_whatsapp
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_phase7_voice_livekit"
down_revision: str | Sequence[str] | None = "0006_phase6_whatsapp"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "voice_channels",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("livekit_url", sa.String(length=500), nullable=False),
        sa.Column("sip_trunk_uri", sa.String(length=500), nullable=False),
        sa.Column("phone_did", sa.String(length=64), nullable=True),
        sa.Column("stt_provider", sa.String(length=64), nullable=False),
        sa.Column("tts_provider", sa.String(length=64), nullable=False),
        sa.Column("voice_id", sa.String(length=120), nullable=False),
        sa.Column("vault_entry_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vault_entry_id"], ["secret_vault_entries.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_voice_channels_tenant_id", "voice_channels", ["tenant_id"])
    op.create_index("ix_voice_channels_agent_id", "voice_channels", ["agent_id"])
    op.create_index("ix_voice_channels_phone_did", "voice_channels", ["phone_did"], unique=True)

    op.create_table(
        "voice_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("voice_channel_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("room_name", sa.String(length=255), nullable=False),
        sa.Column("caller_number", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("recording_url", sa.String(length=500), nullable=True),
        sa.Column("transcript_summary", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["voice_channel_id"], ["voice_channels.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_voice_calls_tenant_id", "voice_calls", ["tenant_id"])
    op.create_index("ix_voice_calls_voice_channel_id", "voice_calls", ["voice_channel_id"])
    op.create_index("ix_voice_calls_agent_id", "voice_calls", ["agent_id"])
    op.create_index("ix_voice_calls_conversation_id", "voice_calls", ["conversation_id"])


def downgrade() -> None:
    op.drop_table("voice_calls")
    op.drop_table("voice_channels")
