"""Storage contract shared by local and managed-object-store adapters."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID


class DocumentStorage(Protocol):
    def healthcheck(self) -> None: ...

    def write_pdf(
        self,
        *,
        organization_id: UUID,
        request_id: UUID,
        sha256: str,
        content: bytes,
    ) -> str: ...

    def read(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...
