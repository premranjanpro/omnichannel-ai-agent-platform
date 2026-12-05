from pathlib import Path
from typing import Protocol
from uuid import UUID

from app.core.config import get_settings


class StorageBackend(Protocol):
    def save_document(self, *, tenant_id: UUID, kb_id: UUID, filename: str, data: bytes) -> str: ...
    def read_document(self, storage_path: str) -> bytes | None: ...
    def presign_download_url(self, storage_path: str, *, expires_in: int = 300) -> str | None: ...


class LocalStorageBackend:
    """Tenant-isolated local file storage with path-traversal protection."""

    def __init__(self, root_dir: str = "./var/uploads") -> None:
        self.root = Path(root_dir).resolve()

    def save_document(
        self, *, tenant_id: UUID, kb_id: UUID, filename: str, data: bytes
    ) -> str:
        safe_name = Path(filename).name
        dest_dir = (self.root / str(tenant_id) / str(kb_id)).resolve()
        if not str(dest_dir).startswith(str(self.root)):
            raise ValueError("Invalid storage path")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / safe_name
        dest_path.write_bytes(data)
        return str(dest_path)

    def read_document(self, storage_path: str) -> bytes | None:
        p = Path(storage_path)
        if not p.exists():
            return None
        return p.read_bytes()

    def presign_download_url(self, storage_path: str, *, expires_in: int = 300) -> str | None:
        return None


class S3StorageBackend:
    """S3 / Cloudflare R2 object storage backend with presigned download URLs."""

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str = "",
        region: str = "auto",
        access_key_id: str = "",
        secret_access_key: str = "",
        client: object | None = None,
    ) -> None:
        self.bucket = bucket
        if client is not None:
            self._client = client
        else:
            import boto3  # type: ignore[import-untyped]

            kwargs: dict[str, str] = {"region_name": region}
            if endpoint_url:
                kwargs["endpoint_url"] = endpoint_url
            if access_key_id and secret_access_key:
                kwargs["aws_access_key_id"] = access_key_id
                kwargs["aws_secret_access_key"] = secret_access_key
            self._client = boto3.client("s3", **kwargs)

    def save_document(
        self, *, tenant_id: UUID, kb_id: UUID, filename: str, data: bytes
    ) -> str:
        safe_name = Path(filename).name
        key = f"{tenant_id}/{kb_id}/{safe_name}"
        self._client.put_object(Bucket=self.bucket, Key=key, Body=data)  # type: ignore[attr-defined]
        return f"s3://{self.bucket}/{key}"

    def _parse_key(self, storage_path: str) -> str:
        prefix = f"s3://{self.bucket}/"
        if storage_path.startswith(prefix):
            return storage_path[len(prefix) :]
        return storage_path

    def read_document(self, storage_path: str) -> bytes | None:
        key = self._parse_key(storage_path)
        try:
            obj = self._client.get_object(Bucket=self.bucket, Key=key)  # type: ignore[attr-defined]
            return obj["Body"].read()
        except Exception:
            return None

    def presign_download_url(self, storage_path: str, *, expires_in: int = 300) -> str | None:
        key = self._parse_key(storage_path)
        return str(
            self._client.generate_presigned_url(  # type: ignore[attr-defined]
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=expires_in,
            )
        )


def build_storage_backend() -> LocalStorageBackend | S3StorageBackend:
    settings = get_settings()
    if settings.s3_bucket:
        return S3StorageBackend(
            bucket=settings.s3_bucket,
            endpoint_url=settings.s3_endpoint_url,
            region=settings.s3_region,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
        )
    return LocalStorageBackend()


storage_backend: LocalStorageBackend | S3StorageBackend = build_storage_backend()
