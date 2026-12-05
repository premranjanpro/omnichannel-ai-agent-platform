import csv
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.core.config import get_settings
from app.core.storage import storage_backend
from app.database.models import GeneratedFile
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/files", tags=["files-and-reports"])


class GenerateCsvRequest(BaseModel):
    filename: str = Field(default="report.csv", min_length=3, max_length=120)
    headers: list[str] = Field(min_length=1)
    rows: list[list[Any]] = Field(default_factory=list)


class GeneratePdfRequest(BaseModel):
    filename: str = Field(default="report.pdf", min_length=3, max_length=120)
    title: str = Field(default="AgentOS Report", min_length=1, max_length=200)
    lines: list[str] = Field(default_factory=list)


def _render_minimal_pdf(title: str, lines: list[str]) -> bytes:
    """Build a valid single-page PDF-1.4 document with Helvetica text."""
    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text_ops = [f"BT /F1 14 Tf 50 760 Td ({_esc(title)}) Tj ET"]
    y = 735
    for line in lines[:40]:
        text_ops.append(f"BT /F1 10 Tf 50 {y} Td ({_esc(line)}) Tj ET")
        y -= 16
    stream = "\n".join(text_ops).encode("latin-1", errors="replace")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _sign_download_token(*, file_id: UUID, tenant_id: UUID, ttl_seconds: int = 300) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "purpose": "file_download",
        "file_id": str(file_id),
        "tenant_id": str(tenant_id),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


@router.post("/generate-csv", status_code=status.HTTP_201_CREATED)
async def generate_csv_report(
    body: GenerateCsvRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Generate a tenant-scoped CSV report and store it safely."""
    assert auth.tenant is not None
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(body.headers)
    for row in body.rows:
        writer.writerow(row)
    raw_bytes = buf.getvalue().encode("utf-8")

    safe_name = Path(body.filename).name
    if not safe_name.endswith(".csv"):
        safe_name += ".csv"
    stored_path = storage_backend.save_document(
        tenant_id=auth.tenant.id,
        kb_id=auth.tenant.id,
        filename=f"report_{safe_name}",
        data=raw_bytes,
    )

    rec = GeneratedFile(
        tenant_id=auth.tenant.id,
        filename=safe_name,
        content_type="text/csv",
        storage_path=stored_path,
    )
    db.add(rec)
    await db.commit()
    await db.refresh(rec)

    token = _sign_download_token(file_id=rec.id, tenant_id=auth.tenant.id)
    return {
        "file_id": str(rec.id),
        "filename": rec.filename,
        "download_url": f"/api/v1/files/download/{token}",
    }


@router.post("/generate-pdf", status_code=status.HTTP_201_CREATED)
async def generate_pdf_report(
    body: GeneratePdfRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Generate a tenant-scoped PDF report and store it safely."""
    assert auth.tenant is not None
    raw_bytes = _render_minimal_pdf(body.title, body.lines)
    safe_name = Path(body.filename).name
    if not safe_name.endswith(".pdf"):
        safe_name += ".pdf"

    stored_path = storage_backend.save_document(
        tenant_id=auth.tenant.id,
        kb_id=auth.tenant.id,
        filename=f"report_{safe_name}",
        data=raw_bytes,
    )
    rec = GeneratedFile(
        tenant_id=auth.tenant.id,
        filename=safe_name,
        content_type="application/pdf",
        storage_path=stored_path,
    )
    db.add(rec)
    await db.commit()
    await db.refresh(rec)

    token = _sign_download_token(file_id=rec.id, tenant_id=auth.tenant.id)
    return {
        "file_id": str(rec.id),
        "filename": rec.filename,
        "content_type": rec.content_type,
        "download_url": f"/api/v1/files/download/{token}",
    }


@router.get("")
async def list_generated_files(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    res = await db.execute(
        select(GeneratedFile)
        .where(GeneratedFile.tenant_id == auth.tenant.id)
        .order_by(desc(GeneratedFile.created_at))
    )
    return [
        {
            "id": str(f.id),
            "filename": f.filename,
            "content_type": f.content_type,
            "download_url": f"/api/v1/files/download/{_sign_download_token(file_id=f.id, tenant_id=auth.tenant.id)}",
            "created_at": f.created_at.isoformat(),
        }
        for f in res.scalars().all()
    ]


@router.get("/{file_id}/signed-url")
async def get_signed_download_url(
    file_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    assert auth.tenant is not None
    res = await db.execute(
        select(GeneratedFile).where(
            GeneratedFile.id == file_id, GeneratedFile.tenant_id == auth.tenant.id
        )
    )
    rec = res.scalar_one_or_none()
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    presigned = storage_backend.presign_download_url(rec.storage_path, expires_in=300)
    if presigned:
        return {"download_url": presigned, "expires_in_seconds": "300"}
    token = _sign_download_token(file_id=rec.id, tenant_id=auth.tenant.id)
    return {"download_url": f"/api/v1/files/download/{token}", "expires_in_seconds": "300"}


@router.get("/download/{token}")
async def download_signed_file(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Serve a file only if the signed token is valid and unexpired."""
    settings = get_settings()
    try:
        claims = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        if claims.get("purpose") != "file_download":
            raise ValueError("Invalid token purpose")
        file_id = UUID(claims["file_id"])
        tenant_id = UUID(claims["tenant_id"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired download link",
        ) from exc

    res = await db.execute(
        select(GeneratedFile).where(
            GeneratedFile.id == file_id, GeneratedFile.tenant_id == tenant_id
        )
    )
    rec = res.scalar_one_or_none()
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    content = storage_backend.read_document(rec.storage_path)
    if content is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored file missing")
    return Response(
        content=content,
        media_type=rec.content_type,
        headers={"Content-Disposition": f'attachment; filename="{rec.filename}"'},
    )
