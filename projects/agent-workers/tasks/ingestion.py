"""Background document ingestion & pgvector embedding task."""

from uuid import UUID

from app.core.storage import storage_backend
from app.database.models import AuditLog, IngestionJob
from app.database.session import AsyncSessionLocal, set_tenant_rls_context
from app.rag.ingestion import run_ingestion_job


async def process_ingestion_job(
    ctx: dict, job_id_str: str, storage_path: str
) -> dict[str, str | int]:
    """Read uploaded doc from S3/R2 or local storage, chunk, embed, and sync pgvector."""
    file_bytes = storage_backend.read_document(storage_path)
    if file_bytes is None:
        raise FileNotFoundError(f"Document bytes missing at {storage_path}")

    session_factory = ctx.get("session_factory") or AsyncSessionLocal
    async with session_factory() as db:
        await set_tenant_rls_context(db, tenant_id=None, is_superadmin=True)
        job: IngestionJob = await run_ingestion_job(
            db, job_id=UUID(job_id_str), file_bytes=file_bytes
        )
        db.add(
            AuditLog(
                tenant_id=job.tenant_id,
                action=f"worker.ingestion_{job.status}",
                target_type="ingestion_job",
                target_id=str(job.id),
                details_json={"chunks_created": job.chunks_created, "storage_path": storage_path},
            )
        )
        await db.commit()
        return {"job_id": str(job.id), "status": job.status, "chunks": job.chunks_created}
