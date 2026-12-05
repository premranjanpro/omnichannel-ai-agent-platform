"""Phase 28 CustomerProfile password_hash column

Revision ID: 0017_customer_password_field
Revises: 0016_dual_billing_wallets
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_customer_password_field"
down_revision: str | Sequence[str] | None = "0016_dual_billing_wallets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "customer_profiles",
        sa.Column("password_hash", sa.String(255), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("customer_profiles", "password_hash")
