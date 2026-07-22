"""Public contracts for validated PDF documents."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.document import DocumentParseStatus, OCRStatus


class PageTextResponse(BaseModel):
    """One-based page text and its extraction provenance."""

    model_config = ConfigDict(extra="ignore")

    page_number: int = Field(ge=1)
    text: str
    method: str
    confidence: float = Field(ge=0, le=1)
    rotation: int = 0
    has_visual_content: bool = False


class DocumentResponse(BaseModel):
    """Document metadata without exposing host filesystem paths."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    organization_id: UUID
    procurement_request_id: UUID
    original_filename: str
    mime_type: str
    size_bytes: int = Field(gt=0)
    sha256: str = Field(min_length=64, max_length=64)
    parse_status: DocumentParseStatus
    parser_name: str
    page_count: int = Field(gt=0)
    page_text: list[PageTextResponse]
    ocr_status: OCRStatus
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    """Stable pagination envelope for request documents."""

    model_config = ConfigDict(extra="forbid")

    items: list[DocumentResponse]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
