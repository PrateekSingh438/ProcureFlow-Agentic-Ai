"""Validated document-storage construction shared by startup and API dependencies."""

from __future__ import annotations

from pathlib import Path

from app.core.config import Settings
from app.storage.base import DocumentStorage
from app.storage.local import LocalDocumentStorage
from app.storage.s3 import S3DocumentStorage


def build_document_storage(settings: Settings) -> DocumentStorage:
    """Build the configured adapter, failing during application startup on invalid setup."""

    if settings.document_storage_backend == "s3":
        return S3DocumentStorage(
            bucket=settings.s3_bucket or "",
            endpoint_url=settings.s3_endpoint_url or None,
            region_name=settings.s3_region or None,
            prefix=settings.s3_prefix,
            addressing_style=settings.s3_addressing_style,
            server_side_encryption=settings.s3_server_side_encryption,
        )
    return LocalDocumentStorage(Path(settings.procureflow_document_storage_path))
