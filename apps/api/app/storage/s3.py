"""S3-compatible content-addressed document storage."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from typing import Literal, Protocol, cast
from uuid import UUID

from app.storage.local import (
    InvalidStorageKeyError,
    LocalDocumentStorage,
    StorageError,
    verify_content_digest,
)


class _ReadableBody(Protocol):
    def read(self) -> bytes: ...


class S3Client(Protocol):
    """Minimal structural contract used from a boto3-compatible S3 client."""

    def put_object(
        self,
        *,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str,
        Metadata: Mapping[str, str],
        ServerSideEncryption: str | None = None,
    ) -> object: ...

    def get_object(self, *, Bucket: str, Key: str) -> Mapping[str, object]: ...

    def delete_object(self, *, Bucket: str, Key: str) -> object: ...

    def head_bucket(self, *, Bucket: str) -> object: ...


class S3DocumentStorage:
    """Store immutable PDFs in AWS S3 or an S3-compatible managed service."""

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None = None,
        region_name: str | None = None,
        prefix: str = "documents",
        addressing_style: Literal["auto", "path", "virtual"] = "auto",
        server_side_encryption: str | None = "AES256",
        client: S3Client | None = None,
    ) -> None:
        if not bucket.strip():
            raise ValueError("bucket is required")
        if addressing_style not in {"auto", "path", "virtual"}:
            raise ValueError("addressing_style must be auto, path, or virtual")
        self.bucket = bucket.strip()
        self.prefix = prefix.strip("/").replace("\\", "/")
        self.addressing_style = addressing_style
        self.server_side_encryption = (
            server_side_encryption.strip() if server_side_encryption else None
        )
        if self.prefix and (
            "\x00" in self.prefix
            or any(segment in {"", ".", ".."} for segment in self.prefix.split("/"))
        ):
            raise ValueError("prefix must contain safe object-key segments")
        if client is None:
            try:
                boto3 = importlib.import_module("boto3")
                config_module = importlib.import_module("botocore.config")
            except ImportError as exc:
                raise StorageError("Install ProcureFlow with the s3 extra") from exc
            config_factory = cast(Callable[..., object], config_module.Config)
            client_factory = cast(Callable[..., object], boto3.client)
            client = cast(
                S3Client,
                client_factory(
                    "s3",
                    endpoint_url=endpoint_url,
                    region_name=region_name,
                    config=config_factory(s3={"addressing_style": addressing_style}),
                ),
            )
        self.client = client

    def healthcheck(self) -> None:
        """Verify that credentials can reach the configured bucket."""

        try:
            self.client.head_bucket(Bucket=self.bucket)
        except Exception as exc:
            raise StorageError("Object storage is unavailable") from exc

    def _key(self, organization_id: UUID, request_id: UUID, sha256: str) -> str:
        content_key = LocalDocumentStorage.build_key(organization_id, request_id, sha256)
        return f"{self.prefix}/{content_key}" if self.prefix else content_key

    def _validate_key(self, key: str) -> str:
        normalized = key.replace("\\", "/")
        if not normalized or normalized.startswith("/") or ".." in normalized.split("/"):
            raise InvalidStorageKeyError("invalid object storage key")
        if self.prefix and not normalized.startswith(f"{self.prefix}/"):
            raise InvalidStorageKeyError("object storage key is outside the configured prefix")
        return normalized

    def write_pdf(
        self,
        *,
        organization_id: UUID,
        request_id: UUID,
        sha256: str,
        content: bytes,
    ) -> str:
        key = self._key(organization_id, request_id, sha256)
        verify_content_digest(content, sha256)
        try:
            if self.server_side_encryption is None:
                self.client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=content,
                    ContentType="application/pdf",
                    Metadata={"sha256": sha256},
                )
            else:
                self.client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=content,
                    ContentType="application/pdf",
                    Metadata={"sha256": sha256},
                    ServerSideEncryption=self.server_side_encryption,
                )
        except Exception as exc:
            raise StorageError("Object storage write failed") from exc
        return key

    def read(self, key: str) -> bytes:
        safe_key = self._validate_key(key)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=safe_key)
            body = cast(_ReadableBody, response["Body"])
            content = body.read()
            if not isinstance(content, bytes):
                raise TypeError("Object storage returned a non-bytes body")
            return content
        except Exception as exc:
            raise StorageError("Object storage read failed") from exc

    def delete(self, key: str) -> None:
        safe_key = self._validate_key(key)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=safe_key)
        except Exception as exc:
            raise StorageError("Object storage delete failed") from exc
