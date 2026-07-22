"""Secure PDF validation, page extraction, OCR fallback, and persistence."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import io
import re
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document, DocumentParseStatus, OCRStatus
from app.storage.base import DocumentStorage

DEFAULT_MAX_PDF_BYTES = 25 * 1024 * 1024
PDF_HEADER_SCAN_BYTES = 1024
_PDF_MIME_TYPES = frozenset({"application/pdf", "application/x-pdf"})


class DocumentError(ValueError):
    """Base class for safe, user-facing document failures."""

    code = "document_error"


class InvalidPDFError(DocumentError):
    code = "invalid_pdf"


class CorruptPDFError(InvalidPDFError):
    code = "corrupt_pdf"


class PasswordProtectedPDFError(InvalidPDFError):
    code = "password_protected_pdf"


class EmptyPDFError(InvalidPDFError):
    code = "empty_pdf"


class PDFTooLargeError(DocumentError):
    code = "pdf_too_large"


class DocumentParserUnavailableError(DocumentError):
    code = "parser_unavailable"


class DuplicateDocumentError(DocumentError):
    code = "duplicate_document"

    def __init__(self, existing_document: Document) -> None:
        super().__init__("this PDF has already been uploaded by the organization")
        self.existing_document = existing_document


@dataclass(frozen=True, slots=True)
class OCRResult:
    """Text and confidence emitted by an OCR adapter."""

    text: str
    confidence: float


class OCRProvider(Protocol):
    """Pluggable OCR provider used only for image-only pages."""

    name: str

    def recognize(
        self,
        image: bytes,
        *,
        page_number: int,
        rotation: int,
    ) -> OCRResult: ...


@dataclass(frozen=True, slots=True)
class ParsedPage:
    """A one-based page mapping retained throughout extraction."""

    page_number: int
    text: str
    method: str
    confidence: float
    rotation: int = 0
    has_visual_content: bool = False

    def as_json(self) -> dict[str, object]:
        return {
            "page_number": self.page_number,
            "text": self.text,
            "method": self.method,
            "confidence": self.confidence,
            "rotation": self.rotation,
            "has_visual_content": self.has_visual_content,
        }


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """Parser-neutral representation of a validated PDF."""

    pages: tuple[ParsedPage, ...]
    parser_name: str
    ocr_status: OCRStatus

    @property
    def page_count(self) -> int:
        return len(self.pages)


@dataclass(frozen=True, slots=True)
class PreparedDocument:
    """Validated bytes plus deterministic metadata ready for persistence."""

    original_filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    parsed: ParsedDocument


class DocumentParser(Protocol):
    """Boundary that keeps parser dependencies replaceable and testable."""

    def parse(self, content: bytes) -> ParsedDocument: ...


class TesseractOCR:
    """Optional local OCR adapter; imports its dependencies only when invoked."""

    name = "tesseract"

    def recognize(
        self,
        image: bytes,
        *,
        page_number: int,
        rotation: int,
    ) -> OCRResult:
        del page_number, rotation
        try:
            image_module = importlib.import_module("PIL.Image")
            pytesseract = importlib.import_module("pytesseract")
        except ImportError as exc:
            raise DocumentParserUnavailableError("OCR dependencies are not installed") from exc
        opened_image = image_module.open(io.BytesIO(image))
        text = str(pytesseract.image_to_string(opened_image)).strip()
        # Tesseract confidence APIs vary across supported package versions. A
        # conservative confidence makes every OCR-only value reviewable.
        return OCRResult(text=text, confidence=0.68 if text else 0.0)


class PyMuPDFParser:
    """Page-stable text extraction with optional image-page OCR fallback."""

    name = "pymupdf"

    def __init__(self, ocr_provider: OCRProvider | None = None) -> None:
        self._ocr_provider = ocr_provider

    def parse(self, content: bytes) -> ParsedDocument:
        try:
            fitz: Any = importlib.import_module("fitz")
        except ImportError as exc:
            raise DocumentParserUnavailableError(
                "PyMuPDF is required to parse PDF documents"
            ) from exc

        document: Any | None = None
        try:
            document = fitz.open(stream=content, filetype="pdf")
            if bool(getattr(document, "needs_pass", False)) or bool(
                getattr(document, "is_encrypted", False)
            ):
                raise PasswordProtectedPDFError("password-protected PDFs are not accepted")
            page_count = int(getattr(document, "page_count", len(document)))
            if page_count <= 0:
                raise EmptyPDFError("PDF contains no pages")

            pages: list[ParsedPage] = []
            ocr_attempted = False
            ocr_failed = False
            ocr_unavailable = False
            for index in range(page_count):
                page: Any = document.load_page(index)
                rotation = int(getattr(page, "rotation", 0) or 0)
                direct_text = str(page.get_text("text") or "").strip()
                images: list[Any] = list(page.get_images(full=True) or [])
                has_visual_content = bool(images)
                if direct_text:
                    pages.append(
                        ParsedPage(
                            page_number=index + 1,
                            text=direct_text,
                            method="pymupdf_text",
                            confidence=1.0,
                            rotation=rotation,
                            has_visual_content=has_visual_content,
                        )
                    )
                    continue

                if has_visual_content and self._ocr_provider is not None:
                    ocr_attempted = True
                    try:
                        pixmap: Any = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0), alpha=False)
                        ocr_result = self._ocr_provider.recognize(
                            bytes(pixmap.tobytes("png")),
                            page_number=index + 1,
                            rotation=rotation,
                        )
                        pages.append(
                            ParsedPage(
                                page_number=index + 1,
                                text=ocr_result.text.strip(),
                                method=f"ocr_{self._ocr_provider.name}",
                                confidence=max(0.0, min(1.0, ocr_result.confidence)),
                                rotation=rotation,
                                has_visual_content=True,
                            )
                        )
                    except DocumentParserUnavailableError:
                        ocr_unavailable = True
                        pages.append(self._unavailable_ocr_page(index + 1, rotation))
                    except Exception:
                        ocr_failed = True
                        pages.append(self._failed_ocr_page(index + 1, rotation))
                    continue

                if has_visual_content:
                    ocr_unavailable = True
                    pages.append(self._unavailable_ocr_page(index + 1, rotation))
                else:
                    pages.append(
                        ParsedPage(
                            page_number=index + 1,
                            text="",
                            method="blank",
                            confidence=0.0,
                            rotation=rotation,
                        )
                    )

            if not any(page.text for page in pages) and not any(
                page.has_visual_content for page in pages
            ):
                raise EmptyPDFError("PDF contains no text or images")

            if ocr_failed:
                ocr_status = OCRStatus.failed
            elif ocr_unavailable:
                ocr_status = OCRStatus.unavailable
            elif ocr_attempted:
                ocr_status = OCRStatus.completed
            else:
                ocr_status = OCRStatus.not_required
            return ParsedDocument(tuple(pages), self.name, ocr_status)
        except (PasswordProtectedPDFError, EmptyPDFError):
            raise
        except Exception as exc:
            message = str(exc).lower()
            if "password" in message or "encrypt" in message:
                raise PasswordProtectedPDFError("password-protected PDFs are not accepted") from exc
            raise CorruptPDFError("PDF could not be parsed") from exc
        finally:
            if document is not None:
                document.close()

    @staticmethod
    def _unavailable_ocr_page(page_number: int, rotation: int) -> ParsedPage:
        return ParsedPage(
            page_number=page_number,
            text="",
            method="ocr_unavailable",
            confidence=0.0,
            rotation=rotation,
            has_visual_content=True,
        )

    @staticmethod
    def _failed_ocr_page(page_number: int, rotation: int) -> ParsedPage:
        return ParsedPage(
            page_number=page_number,
            text="",
            method="ocr_failed",
            confidence=0.0,
            rotation=rotation,
            has_visual_content=True,
        )


class DocumentIngestionService:
    """Validate, de-duplicate, parse, store, and register an uploaded PDF."""

    def __init__(
        self,
        session: AsyncSession,
        storage: DocumentStorage,
        parser: DocumentParser,
        *,
        max_pdf_bytes: int = DEFAULT_MAX_PDF_BYTES,
    ) -> None:
        if max_pdf_bytes <= 0:
            raise ValueError("max_pdf_bytes must be positive")
        self._session = session
        self._storage = storage
        self._parser = parser
        self._max_pdf_bytes = max_pdf_bytes

    def prepare(self, content: bytes, *, filename: str, content_type: str) -> PreparedDocument:
        original_filename, normalized_mime = validate_pdf_upload(
            content,
            filename=filename,
            content_type=content_type,
            max_pdf_bytes=self._max_pdf_bytes,
        )
        parsed = self._parser.parse(content)
        if parsed.page_count <= 0:
            raise EmptyPDFError("PDF contains no pages")
        return PreparedDocument(
            original_filename=original_filename,
            mime_type=normalized_mime,
            size_bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
            parsed=parsed,
        )

    async def ingest(
        self,
        content: bytes,
        *,
        filename: str,
        content_type: str,
        organization_id: UUID,
        procurement_request_id: UUID,
        created_by: UUID,
    ) -> Document:
        original_filename, normalized_mime = validate_pdf_upload(
            content,
            filename=filename,
            content_type=content_type,
            max_pdf_bytes=self._max_pdf_bytes,
        )
        digest = hashlib.sha256(content).hexdigest()
        existing = await self._session.scalar(
            select(Document).where(
                Document.organization_id == organization_id,
                Document.sha256 == digest,
            )
        )
        if existing is not None:
            raise DuplicateDocumentError(existing)

        parsed = await asyncio.to_thread(self._parser.parse, content)
        if parsed.page_count <= 0:
            raise EmptyPDFError("PDF contains no pages")
        storage_key = await asyncio.to_thread(
            self._storage.write_pdf,
            organization_id=organization_id,
            request_id=procurement_request_id,
            sha256=digest,
            content=content,
        )
        parse_status = (
            DocumentParseStatus.needs_ocr
            if parsed.ocr_status in {OCRStatus.unavailable, OCRStatus.failed}
            else DocumentParseStatus.parsed
        )
        document = Document(
            organization_id=organization_id,
            procurement_request_id=procurement_request_id,
            original_filename=original_filename,
            mime_type=normalized_mime,
            size_bytes=len(content),
            sha256=digest,
            storage_key=storage_key,
            parse_status=parse_status,
            parser_name=parsed.parser_name,
            page_count=parsed.page_count,
            page_text=[page.as_json() for page in parsed.pages],
            ocr_status=parsed.ocr_status,
            created_by=created_by,
        )
        self._session.add(document)
        await self._session.flush()
        return document


def validate_pdf_upload(
    content: bytes,
    *,
    filename: str,
    content_type: str,
    max_pdf_bytes: int = DEFAULT_MAX_PDF_BYTES,
) -> tuple[str, str]:
    """Validate outer transport metadata and PDF magic before any parser sees bytes."""

    if not content:
        raise EmptyPDFError("PDF upload is empty")
    if len(content) > max_pdf_bytes:
        raise PDFTooLargeError(f"PDF exceeds the {max_pdf_bytes}-byte upload limit")

    normalized_mime = content_type.partition(";")[0].strip().lower()
    if normalized_mime not in _PDF_MIME_TYPES:
        raise InvalidPDFError("content type must be application/pdf")
    safe_filename = _safe_filename(filename)
    if not safe_filename.lower().endswith(".pdf"):
        raise InvalidPDFError("filename must use a .pdf extension")
    header_offset = content[:PDF_HEADER_SCAN_BYTES].find(b"%PDF-")
    if header_offset < 0:
        raise InvalidPDFError("file does not contain a valid PDF header")
    return safe_filename, "application/pdf"


def _safe_filename(filename: str) -> str:
    if not isinstance(filename, str):
        raise InvalidPDFError("filename is required")
    candidate = re.split(r"[\\/]", filename)[-1].strip()
    candidate = "".join(character for character in candidate if ord(character) >= 32)
    if not candidate or candidate in {".", ".."}:
        raise InvalidPDFError("filename is invalid")
    if len(candidate) > 255:
        raise InvalidPDFError("filename exceeds 255 characters")
    return candidate
