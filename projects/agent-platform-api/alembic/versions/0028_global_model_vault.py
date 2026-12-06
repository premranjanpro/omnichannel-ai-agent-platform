"""Allow nullable tenant_id on secret_vault_entries for global superadmin AI models.

Revision ID: 0028_global_model_vault
Revises: 0027_api_capability_health
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_global_model_vault"
down_revision: str | Sequence[str] | None = "0027_api_capability_health"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("secret_vault_entries", "tenant_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.alter_column("secret_vault_entries", "tenant_id", existing_type=sa.Uuid(), nullable=False)
