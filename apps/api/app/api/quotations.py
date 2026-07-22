"""Quotation upload, extraction, evidence, and list routes."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.db.dependencies import get_session
from app.models.document import Document
from app.models.extracted_field import ExtractedField
from app.models.procurement_request import ProcurementRequest
from app.models.quotation import Quotation
from app.models.user import User
from app.models.vendor import Vendor
from app.schemas.documents import DocumentResponse
from app.schemas.quotation import (
    ExtractedFieldResponse,
    QuotationDetailResponse,
    QuotationExtractionResponse,
    QuotationListResponse,
    QuotationResponse,
    QuotationUploadResponse,
)
from app.security.dependencies import get_current_user
from app.services.documents import (
    DEFAULT_MAX_PDF_BYTES,
    DocumentError,
    DocumentIngestionService,
    DocumentParserUnavailableError,
    DuplicateDocumentError,
    PDFTooLargeError,
    PyMuPDFParser,
    TesseractOCR,
)
from app.services.quotation_extraction import QuotationExtractionService
from app.storage.base import DocumentStorage
from app.storage.factory import build_document_storage

router = APIRouter(tags=["quotations"])
Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]


def get_document_storage(
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentStorage:
    """Return validated storage; the app factory overrides this with its startup singleton."""

    return build_document_storage(settings)


def get_document_ingestion_service(
    session: Session,
    storage: Annotated[DocumentStorage, Depends(get_document_storage)],
) -> DocumentIngestionService:
    return DocumentIngestionService(
        session,
        storage,
        PyMuPDFParser(ocr_provider=TesseractOCR()),
    )


IngestionService = Annotated[
    DocumentIngestionService,
    Depends(get_document_ingestion_service),
]


@router.post(
    "/api/v1/procurement-requests/{request_id}/quotations",
    response_model=QuotationUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_quotation(
    request_id: UUID,
    current_user: CurrentUser,
    session: Session,
    ingestion: IngestionService,
    file: Annotated[UploadFile, File(description="A PDF quotation, maximum 25 MiB")],
    vendor_id: Annotated[UUID | None, Form()] = None,
) -> QuotationUploadResponse:
    """Register, parse, and extract one untrusted quotation PDF."""

    procurement_request = await session.scalar(
        select(ProcurementRequest).where(
            ProcurementRequest.id == request_id,
            ProcurementRequest.organization_id == current_user.organization_id,
        )
    )
    if procurement_request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Procurement request not found",
        )

    try:
        resolved_vendor_id = await _resolve_vendor_id(
            session,
            organization_id=current_user.organization_id,
            vendor_id=vendor_id,
            filename=file.filename or "quotation.pdf",
        )
        content = await _read_limited_upload(file, DEFAULT_MAX_PDF_BYTES)
        document = await ingestion.ingest(
            content,
            filename=file.filename or "",
            content_type=file.content_type or "",
            organization_id=current_user.organization_id,
            procurement_request_id=request_id,
            created_by=current_user.id,
        )
        extraction_service = QuotationExtractionService(session)
        quotation, extraction = await extraction_service.create_and_extract(
            document,
            vendor_id=resolved_vendor_id,
        )
        await session.commit()
    except DuplicateDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": exc.code,
                "message": str(exc),
                "existing_document_id": str(exc.existing_document.id),
            },
        ) from None
    except PDFTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={"code": exc.code, "message": str(exc)},
        ) from None
    except DocumentParserUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": exc.code, "message": str(exc)},
        ) from None
    except DocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code, "message": str(exc)},
        ) from None
    finally:
        await file.close()

    return QuotationUploadResponse(
        document=DocumentResponse.model_validate(document),
        quotation=QuotationResponse.model_validate(quotation),
        extraction=QuotationExtractionResponse.from_result(extraction),
    )


@router.get(
    "/api/v1/procurement-requests/{request_id}/quotations",
    response_model=QuotationListResponse,
)
async def list_quotations(
    request_id: UUID,
    current_user: CurrentUser,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> QuotationListResponse:
    tenant_filter = (
        Quotation.procurement_request_id == request_id,
        Quotation.organization_id == current_user.organization_id,
    )
    quotations = (
        await session.scalars(
            select(Quotation)
            .where(*tenant_filter)
            .order_by(Quotation.created_at.desc(), Quotation.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    total = await session.scalar(select(func.count(Quotation.id)).where(*tenant_filter))
    return QuotationListResponse(
        items=[QuotationResponse.model_validate(quotation) for quotation in quotations],
        total=int(total or 0),
        limit=limit,
        offset=offset,
    )


@router.get("/api/v1/quotations/{quotation_id}", response_model=QuotationDetailResponse)
async def get_quotation(
    quotation_id: UUID,
    current_user: CurrentUser,
    session: Session,
) -> QuotationDetailResponse:
    quotation = await session.scalar(
        select(Quotation)
        .options(selectinload(Quotation.extracted_fields))
        .where(
            Quotation.id == quotation_id,
            Quotation.organization_id == current_user.organization_id,
        )
    )
    if quotation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found",
        )
    return QuotationDetailResponse(
        quotation=QuotationResponse.model_validate(quotation),
        fields=[_field_response(field) for field in quotation.extracted_fields],
    )


@router.post(
    "/api/v1/quotations/{quotation_id}/extract",
    response_model=QuotationExtractionResponse,
)
async def reextract_quotation(
    quotation_id: UUID,
    current_user: CurrentUser,
    session: Session,
) -> QuotationExtractionResponse:
    quotation = await session.scalar(
        select(Quotation).where(
            Quotation.id == quotation_id,
            Quotation.organization_id == current_user.organization_id,
        )
    )
    if quotation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found",
        )
    document = await session.scalar(
        select(Document).where(
            Document.id == quotation.document_id,
            Document.organization_id == current_user.organization_id,
        )
    )
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Quotation source document is unavailable",
        )
    extraction = await QuotationExtractionService(session).extract(quotation, document)
    await session.commit()
    return QuotationExtractionResponse.from_result(extraction)


async def _read_limited_upload(upload: UploadFile, maximum_bytes: int) -> bytes:
    chunks: list[bytes] = []
    received = 0
    while True:
        chunk = await upload.read(min(1024 * 1024, maximum_bytes + 1 - received))
        if not chunk:
            break
        chunks.append(chunk)
        received += len(chunk)
        if received > maximum_bytes:
            raise PDFTooLargeError(f"PDF exceeds the {maximum_bytes}-byte upload limit")
    return b"".join(chunks)


def _field_response(field: ExtractedField) -> ExtractedFieldResponse:
    return ExtractedFieldResponse(
        field_name=field.field_name,
        normalized_value=field.normalized_value,
        raw_value=field.raw_value,
        unit=field.unit,
        source_document_id=field.source_document_id,
        source_page=field.source_page,
        source_excerpt=field.source_excerpt,
        confidence=field.confidence,
        verification_state=field.verification_state,
        extraction_method=field.extraction_method,
    )


async def _resolve_vendor_id(
    session: AsyncSession,
    *,
    organization_id: UUID,
    vendor_id: UUID | None,
    filename: str,
) -> UUID:
    """Validate an explicit tenant vendor or create an upload-only placeholder."""

    if vendor_id is not None:
        vendor = await session.scalar(
            select(Vendor).where(
                Vendor.id == vendor_id,
                Vendor.organization_id == organization_id,
            )
        )
        if vendor is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Vendor not found",
            )
        return vendor.id

    stem = Path(filename).stem
    cleaned = re.sub(r"[_-]+", " ", stem)
    cleaned = re.sub(r"\b(quote|quotation|proposal|rfq)\b", " ", cleaned, flags=re.I)
    vendor_name = " ".join(cleaned.split()).strip()[:255] or "Uploaded quotation vendor"
    existing = await session.scalar(
        select(Vendor).where(
            Vendor.organization_id == organization_id,
            Vendor.name == vendor_name,
        )
    )
    if existing is not None:
        return existing.id
    identifier = uuid.uuid4()
    vendor = Vendor(
        id=identifier,
        organization_id=organization_id,
        name=vendor_name,
        contact_email=f"quotation-{identifier}@vendor.invalid",
        categories=[],
    )
    session.add(vendor)
    await session.flush()
    return vendor.id
