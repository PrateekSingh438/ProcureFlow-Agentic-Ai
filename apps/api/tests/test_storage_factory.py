"""Focused tests for validated document-storage construction."""

from __future__ import annotations

from unittest.mock import patch

from app.core.config import Settings
from app.storage.factory import build_document_storage


def test_factory_wires_s3_compatibility_settings() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///./tmp/storage-factory.db",  # type: ignore[arg-type]
        redis_url="memory://",  # type: ignore[arg-type]
        document_storage_backend="s3",
        s3_bucket="documents",
        s3_endpoint_url="https://project.storage.supabase.co/storage/v1/s3",
        s3_region="us-east-1",
        s3_prefix="quotes",
        s3_addressing_style="path",
        s3_server_side_encryption="",
        _env_file=None,
    )

    with patch("app.storage.factory.S3DocumentStorage") as constructor:
        storage = build_document_storage(settings)

    assert storage is constructor.return_value
    constructor.assert_called_once_with(
        bucket="documents",
        endpoint_url="https://project.storage.supabase.co/storage/v1/s3",
        region_name="us-east-1",
        prefix="quotes",
        addressing_style="path",
        server_side_encryption=None,
    )
