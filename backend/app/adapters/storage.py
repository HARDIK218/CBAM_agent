from __future__ import annotations

import hashlib
import io
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from backend.app.config import get_settings


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class StoredObject:
    storage_key: str
    storage_bucket: str
    sha256_hash: str
    byte_size: int
    mime_type: str


class StorageProvider(ABC):
    @abstractmethod
    def put_bytes(
        self,
        key: str,
        data: bytes,
        mime_type: str = "application/octet-stream",
    ) -> StoredObject:
        """Persist immutable evidence bytes and return hash metadata."""

    @abstractmethod
    def get_bytes(self, key: str) -> bytes:
        """Retrieve raw bytes by storage key."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Check if object exists in vault."""

    def verify_integrity(self, key: str, expected_sha256: str) -> bool:
        raw = self.get_bytes(key)
        return compute_sha256(raw) == expected_sha256


class LocalFilesystemStorageProvider(StorageProvider):
    """Immutable local evidence vault for offline dev and deterministic unit tests."""

    def __init__(self, root_dir: str, bucket: str = "cbam-evidence-vault") -> None:
        self.bucket = bucket
        self.base_path = Path(root_dir) / bucket
        self.base_path.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        safe_key = key.lstrip("/").replace("..", "_")
        path = self.base_path / safe_key
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def put_bytes(
        self,
        key: str,
        data: bytes,
        mime_type: str = "application/octet-stream",
    ) -> StoredObject:
        digest = compute_sha256(data)
        target = self._resolve(key)
        meta_path = Path(f"{target}.meta.json")
        if target.exists():
            existing_hash = compute_sha256(target.read_bytes())
            if existing_hash != digest:
                raise ValueError(
                    f"Immutability violation: key {key!r} already exists with different SHA-256 "
                    f"({existing_hash} != {digest})."
                )
        else:
            target.write_bytes(data)
            meta_path.write_text(
                json.dumps(
                    {
                        "storage_key": key,
                        "bucket": self.bucket,
                        "sha256_hash": digest,
                        "byte_size": len(data),
                        "mime_type": mime_type,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        return StoredObject(
            storage_key=key,
            storage_bucket=self.bucket,
            sha256_hash=digest,
            byte_size=len(data),
            mime_type=mime_type,
        )

    def get_bytes(self, key: str) -> bytes:
        target = self._resolve(key)
        if not target.exists():
            raise FileNotFoundError(f"Evidence object not found: {key}")
        return target.read_bytes()

    def exists(self, key: str) -> bool:
        return self._resolve(key).exists()


class MinIOStorageProvider(StorageProvider):
    """Production MinIO / S3-compatible immutable evidence vault."""

    def __init__(
        self,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        region: str = "ap-south-1",
    ) -> None:
        from minio import Minio

        secure = endpoint.startswith("https://")
        host = endpoint.replace("https://", "").replace("http://", "").rstrip("/")
        self.bucket = bucket
        self.client = Minio(
            host,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
            region=region,
        )
        if not self.client.bucket_exists(bucket):
            self.client.make_bucket(bucket)

    def put_bytes(
        self,
        key: str,
        data: bytes,
        mime_type: str = "application/octet-stream",
    ) -> StoredObject:
        digest = compute_sha256(data)
        safe_key = key.lstrip("/")
        if self.exists(safe_key):
            existing = self.get_bytes(safe_key)
            existing_hash = compute_sha256(existing)
            if existing_hash != digest:
                raise ValueError(
                    f"Immutability violation: MinIO key {safe_key!r} already exists with different SHA-256."
                )
        else:
            self.client.put_object(
                self.bucket,
                safe_key,
                data=io.BytesIO(data),
                length=len(data),
                content_type=mime_type,
                metadata={"sha256": digest},
            )
        return StoredObject(
            storage_key=safe_key,
            storage_bucket=self.bucket,
            sha256_hash=digest,
            byte_size=len(data),
            mime_type=mime_type,
        )

    def get_bytes(self, key: str) -> bytes:
        resp = self.client.get_object(self.bucket, key.lstrip("/"))
        try:
            return resp.read()
        finally:
            resp.close()
            resp.release_conn()

    def exists(self, key: str) -> bool:
        try:
            self.client.stat_object(self.bucket, key.lstrip("/"))
            return True
        except Exception:
            return False


def get_storage_provider(force_local: bool = False) -> StorageProvider:
    settings = get_settings()
    if not force_local and settings.storage_backend == "minio":
        try:
            return MinIOStorageProvider(
                endpoint=settings.minio_endpoint,
                access_key=settings.minio_access_key,
                secret_key=settings.minio_secret_key,
                bucket=settings.minio_bucket,
                region=settings.minio_region,
            )
        except Exception:
            # Graceful fallback for local dev when MinIO container is not running
            pass
    return LocalFilesystemStorageProvider(
        root_dir=settings.local_vault_dir,
        bucket=settings.minio_bucket,
    )
