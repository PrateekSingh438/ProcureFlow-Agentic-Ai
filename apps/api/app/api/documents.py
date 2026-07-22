"""Organization-scoped document metadata and page-text routes."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.dependencies import get_session
from app.models.document import Document
from app.models.user import User
from app.schemas.documents import DocumentListResponse, DocumentResponse
from app.security.dependencies import get_current_user

router = APIRouter(tags=["documents"])
Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/api/v1/documents/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: UUID,
    current_user: CurrentUser,
    session: Session,
) -> DocumentResponse:
    """Return metadata and page-aligned text without exposing a filesystem path."""

    document = await session.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.organization_id == current_user.organization_id,
        )
    )
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    return DocumentResponse.model_validate(document)


@router.get(
    "/api/v1/procurement-requests/{request_id}/documents",
    response_model=DocumentListResponse,
)
async def list_documents(
    request_id: UUID,
    current_user: CurrentUser,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentListResponse:
    """List only documents in the caller's organization and requested aggregate."""

    tenant_filter = (
        Document.procurement_request_id == request_id,
        Document.organization_id == current_user.organization_id,
    )
    documents = (
        await session.scalars(
            select(Document)
            .where(*tenant_filter)
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    total = await session.scalar(select(func.count(Document.id)).where(*tenant_filter))
    return DocumentListResponse(
        items=[DocumentResponse.model_validate(document) for document in documents],
        total=int(total or 0),
        limit=limit,
        offset=offset,
    )
