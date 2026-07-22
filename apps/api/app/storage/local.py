"""Traversal-safe, atomic storage for local development and self-hosting."""

from __future__ import annotations

import hashlib
import hmac
import os
import tempfile
from pathlib import Path
from uuid import UUID


class StorageError(RuntimeError):
    """Base class for storage failures."""


class InvalidStorageKeyError(StorageError):
    """Raised when a key could escape the configured storage root."""


def verify_content_digest(content: bytes, sha256: str) -> None:
    """Reject callers that supply a digest for different content."""

    actual_digest = hashlib.sha256(content).hexdigest()
    if not hmac.compare_digest(actual_digest, sha256):
        raise StorageError("content does not match the supplied sha256 digest")


class LocalDocumentStorage:
    """Content-addressed local storage with no user-controlled path segments."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def healthcheck(self) -> None:
        """Verify that the configured document root is currently writable."""

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".procureflow-health-",
            suffix=".tmp",
            dir=self.root,
        )
        os.close(descriptor)
        Path(temporary_name).unlink(missing_ok=True)

    @staticmethod
    def build_key(organization_id: UUID, request_id: UUID, sha256: str) -> str:
        if len(sha256) != 64 or any(character not in "0123456789abcdef" for character in sha256):
            raise InvalidStorageKeyError("sha256 must be 64 lowercase hexadecimal characters")
        return f"{organization_id}/{request_id}/{sha256[:2]}/{sha256}.pdf"

    def write_pdf(
        self,
        *,
        organization_id: UUID,
        request_id: UUID,
        sha256: str,
        content: bytes,
    ) -> str:
        key = self.build_key(organization_id, request_id, sha256)
        verify_content_digest(content, sha256)
        destination = self._resolve_key(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            if destination.read_bytes() != content:
                raise StorageError("content-addressed storage collision")
            return key

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".procureflow-upload-",
            suffix=".tmp",
            dir=destination.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as temporary_file:
                temporary_file.write(content)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, destination)
        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise
        return key

    def read(self, key: str) -> bytes:
        return self._resolve_key(key).read_bytes()

    def delete(self, key: str) -> None:
        self._resolve_key(key).unlink(missing_ok=True)

    def _resolve_key(self, key: str) -> Path:
        if not key or "\\" in key or Path(key).is_absolute():
            raise InvalidStorageKeyError("invalid document storage key")
        candidate = (self.root / key).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise InvalidStorageKeyError("document storage key escapes storage root") from exc
        return candidate
