"""Phase 17 Native pgvector column & HNSW index on document_chunks

Revision ID: 0011_pgvector_hnsw
Revises: 0010_whatsapp_templates
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_pgvector_hnsw"
down_revision: str | Sequence[str] | None = "0010_whatsapp_templates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS embedding_vec vector(1536);")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_document_chunks_vec_hnsw "
        "ON document_chunks USING hnsw (embedding_vec vector_cosine_ops);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_vec_hnsw;")
    op.execute("ALTER TABLE document_chunks DROP COLUMN IF EXISTS embedding_vec;")
