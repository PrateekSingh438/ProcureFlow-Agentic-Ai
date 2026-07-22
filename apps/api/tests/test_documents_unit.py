"""Unit coverage for hostile upload validation, parsing, OCR, and local storage."""

from __future__ import annotations

import hashlib
import importlib
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest
from app.models.document import OCRStatus
from app.services.documents import (
    CorruptPDFError,
    DocumentIngestionService,
    DuplicateDocumentError,
    EmptyPDFError,
    InvalidPDFError,
    OCRResult,
    ParsedDocument,
    ParsedPage,
    PasswordProtectedPDFError,
    PDFTooLargeError,
    PyMuPDFParser,
    validate_pdf_upload,
)
from app.storage.local import InvalidStorageKeyError, LocalDocumentStorage, StorageError
from app.storage.s3 import S3DocumentStorage
from sqlalchemy.ext.asyncio import AsyncSession


class _NoopSession:
    """Prepare-only tests do not touch persistence."""


class _DuplicateSession:
    def __init__(self, existing: object) -> None:
        self.existing = existing

    async def scalar(self, statement: object) -> object:
        assert "documents.organization_id" in str(statement)
        assert "documents.sha256" in str(statement)
        return self.existing


class _InjectedParser:
    def parse(self, content: bytes) -> ParsedDocument:
        assert content.startswith(b"%PDF-")
        return ParsedDocument(
            pages=(
                ParsedPage(1, "first page", "fake_text", 1.0),
                ParsedPage(2, "second page", "fake_text", 1.0),
            ),
            parser_name="injected",
            ocr_status=OCRStatus.not_required,
        )


class _OCR:
    name = "test"

    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    def recognize(
        self,
        image: bytes,
        *,
        page_number: int,
        rotation: int,
    ) -> OCRResult:
        assert image == b"png"
        self.calls.append((page_number, rotation))
        return OCRResult(f"OCR page {page_number}", 0.91)


class _FakePixmap:
    def tobytes(self, image_type: str) -> bytes:
        assert image_type == "png"
        return b"png"


class _FakePage:
    def __init__(
        self,
        text: str,
        *,
        images: bool = False,
        rotation: int = 0,
    ) -> None:
        self._text = text
        self._images = images
        self.rotation = rotation

    def get_text(self, kind: str) -> str:
        assert kind == "text"
        return self._text

    def get_images(self, *, full: bool) -> list[tuple[int]]:
        assert full is True
        return [(1,)] if self._images else []

    def get_pixmap(self, **kwargs: object) -> _FakePixmap:
        assert kwargs["alpha"] is False
        return _FakePixmap()


class _FakeDocument:
    def __init__(
        self,
        pages: list[_FakePage],
        *,
        needs_pass: bool = False,
    ) -> None:
        self._pages = pages
        self.page_count = len(pages)
        self.needs_pass = needs_pass
        self.is_encrypted = False
        self.closed = False

    def __len__(self) -> int:
        return len(self._pages)

    def load_page(self, index: int) -> _FakePage:
        return self._pages[index]

    def close(self) -> None:
        self.closed = True


def _install_fake_fitz(monkeypatch: pytest.MonkeyPatch, document: _FakeDocument) -> None:
    fake_fitz = SimpleNamespace(
        open=lambda **_: document,
        Matrix=lambda *_: object(),
    )
    original_import = importlib.import_module

    def fake_import(name: str) -> Any:
        return fake_fitz if name == "fitz" else original_import(name)

    monkeypatch.setattr(importlib, "import_module", fake_import)


def test_validate_and_prepare_keeps_one_based_page_mapping() -> None:
    content = b"%PDF-1.7\nsynthetic"
    with TemporaryDirectory(dir=Path.cwd()) as directory:
        service = DocumentIngestionService(
            cast(AsyncSession, _NoopSession()),
            LocalDocumentStorage(directory),
            _InjectedParser(),
        )
        prepared = service.prepare(
            content,
            filename="../../vendor quote.PDF",
            content_type="application/pdf; charset=binary",
        )

    assert prepared.original_filename == "vendor quote.PDF"
    assert prepared.sha256 == hashlib.sha256(content).hexdigest()
    assert [page.page_number for page in prepared.parsed.pages] == [1, 2]
    assert [page.text for page in prepared.parsed.pages] == ["first page", "second page"]


@pytest.mark.parametrize(
    ("content", "filename", "content_type", "error_type"),
    [
        (b"", "quote.pdf", "application/pdf", EmptyPDFError),
        (b"not a pdf", "quote.pdf", "application/pdf", InvalidPDFError),
        (b"%PDF-1.7", "quote.exe", "application/pdf", InvalidPDFError),
        (b"%PDF-1.7", "quote.pdf", "text/plain", InvalidPDFError),
    ],
)
def test_outer_upload_validation_rejects_invalid_input(
    content: bytes,
    filename: str,
    content_type: str,
    error_type: type[Exception],
) -> None:
    with pytest.raises(error_type):
        validate_pdf_upload(content, filename=filename, content_type=content_type)


def test_large_pdf_is_rejected_before_parsing() -> None:
    with pytest.raises(PDFTooLargeError):
        validate_pdf_upload(
            b"%PDF-123456",
            filename="quote.pdf",
            content_type="application/pdf",
            max_pdf_bytes=5,
        )


@pytest.mark.asyncio
async def test_duplicate_upload_is_detected_before_parser_or_storage() -> None:
    existing = cast(Any, SimpleNamespace(id=uuid4()))
    session = cast(AsyncSession, _DuplicateSession(existing))
    with TemporaryDirectory(dir=Path.cwd()) as directory:
        service = DocumentIngestionService(
            session,
            LocalDocumentStorage(directory),
            _InjectedParser(),
        )
        with pytest.raises(DuplicateDocumentError) as error:
            await service.ingest(
                b"%PDF-1.7\nduplicate",
                filename="quote.pdf",
                content_type="application/pdf",
                organization_id=uuid4(),
                procurement_request_id=uuid4(),
                created_by=uuid4(),
            )

    assert error.value.existing_document is existing


def test_local_storage_is_content_addressed_idempotent_and_traversal_safe() -> None:
    with TemporaryDirectory(dir=Path.cwd()) as directory:
        storage = LocalDocumentStorage(directory)
        organization_id = uuid4()
        request_id = uuid4()
        content = b"%PDF-1.7\nbody"
        digest = hashlib.sha256(content).hexdigest()

        first_key = storage.write_pdf(
            organization_id=organization_id,
            request_id=request_id,
            sha256=digest,
            content=content,
        )
        second_key = storage.write_pdf(
            organization_id=organization_id,
            request_id=request_id,
            sha256=digest,
            content=content,
        )

        assert first_key == second_key
        assert storage.read(first_key) == content
        with pytest.raises(InvalidStorageKeyError):
            storage.read("../../outside.pdf")
        with pytest.raises(InvalidStorageKeyError):
            storage.read("C:\\outside.pdf")

        with pytest.raises(StorageError, match="does not match"):
            storage.write_pdf(
                organization_id=organization_id,
                request_id=request_id,
                sha256=digest,
                content=b"different content",
            )


class _S3Body:
    def __init__(self, content: bytes) -> None:
        self._content = content

    def read(self) -> bytes:
        return self._content


_MISSING_S3_HEADER = object()


class _S3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.server_side_encryption: object = _MISSING_S3_HEADER

    def put_object(
        self,
        *,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str,
        Metadata: Mapping[str, str],
        ServerSideEncryption: object = _MISSING_S3_HEADER,
    ) -> object:
        assert ContentType == "application/pdf"
        assert Metadata["sha256"]
        self.server_side_encryption = ServerSideEncryption
        self.objects[(Bucket, Key)] = Body
        return {}

    def get_object(self, *, Bucket: str, Key: str) -> Mapping[str, object]:
        return {"Body": _S3Body(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket: str, Key: str) -> object:
        self.objects.pop((Bucket, Key))
        return {}

    def head_bucket(self, *, Bucket: str) -> object:
        assert Bucket
        return {}


def test_s3_storage_uses_safe_typed_keys_and_round_trips_bytes() -> None:
    client = _S3Client()
    storage = S3DocumentStorage(bucket=" demo-bucket ", prefix="", client=client)
    organization_id = uuid4()
    request_id = uuid4()
    content = b"%PDF-1.7\nmanaged object"
    digest = hashlib.sha256(content).hexdigest()

    key = storage.write_pdf(
        organization_id=organization_id,
        request_id=request_id,
        sha256=digest,
        content=content,
    )

    assert storage.bucket == "demo-bucket"
    assert client.server_side_encryption == "AES256"
    storage.healthcheck()
    assert storage.read(key) == content
    storage.delete(key)
    with pytest.raises(StorageError, match="read failed"):
        storage.read(key)
    with pytest.raises(ValueError, match="safe object-key"):
        S3DocumentStorage(bucket="demo", prefix="../outside", client=client)


def test_s3_storage_omits_unsupported_server_side_encryption_header() -> None:
    client = _S3Client()
    storage = S3DocumentStorage(
        bucket="documents",
        addressing_style="path",
        server_side_encryption=None,
        client=client,
    )
    organization_id = uuid4()
    request_id = uuid4()
    content = b"%PDF-1.7\nsupabase object"
    digest = hashlib.sha256(content).hexdigest()

    storage.write_pdf(
        organization_id=organization_id,
        request_id=request_id,
        sha256=digest,
        content=content,
    )

    assert storage.addressing_style == "path"
    assert client.server_side_encryption is _MISSING_S3_HEADER


def test_s3_storage_passes_path_addressing_to_botocore(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _S3Client()
    captured_config: dict[str, object] = {}
    captured_client: dict[str, object] = {}
    original_import = importlib.import_module

    def config_factory(**kwargs: object) -> object:
        captured_config.update(kwargs)
        return "botocore-config"

    def client_factory(service: str, **kwargs: object) -> _S3Client:
        captured_client["service"] = service
        captured_client.update(kwargs)
        return client

    def fake_import(name: str) -> Any:
        if name == "boto3":
            return SimpleNamespace(client=client_factory)
        if name == "botocore.config":
            return SimpleNamespace(Config=config_factory)
        return original_import(name)

    monkeypatch.setattr(importlib, "import_module", fake_import)

    storage = S3DocumentStorage(
        bucket="documents",
        endpoint_url="https://project.storage.supabase.co/storage/v1/s3",
        region_name="us-east-1",
        addressing_style="path",
        server_side_encryption=None,
    )

    assert storage.client is client
    assert captured_config == {"s3": {"addressing_style": "path"}}
    assert captured_client == {
        "service": "s3",
        "endpoint_url": "https://project.storage.supabase.co/storage/v1/s3",
        "region_name": "us-east-1",
        "config": "botocore-config",
    }


def test_pymupdf_parser_extracts_text_and_ocr_with_correct_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_document = _FakeDocument(
        [
            _FakePage("native page"),
            _FakePage("", images=True, rotation=90),
        ]
    )
    _install_fake_fitz(monkeypatch, fake_document)
    ocr = _OCR()

    parsed = PyMuPDFParser(ocr).parse(b"%PDF-1.7")

    assert parsed.ocr_status is OCRStatus.completed
    assert [(page.page_number, page.text) for page in parsed.pages] == [
        (1, "native page"),
        (2, "OCR page 2"),
    ]
    assert parsed.pages[1].method == "ocr_test"
    assert ocr.calls == [(2, 90)]
    assert fake_document.closed is True


def test_scanned_pdf_gracefully_marks_ocr_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_document = _FakeDocument([_FakePage("", images=True)])
    _install_fake_fitz(monkeypatch, fake_document)

    parsed = PyMuPDFParser().parse(b"%PDF-1.7")

    assert parsed.ocr_status is OCRStatus.unavailable
    assert parsed.pages[0].method == "ocr_unavailable"
    assert parsed.pages[0].has_visual_content is True


def test_empty_and_password_protected_pdfs_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blank_document = _FakeDocument([_FakePage("")])
    _install_fake_fitz(monkeypatch, blank_document)
    with pytest.raises(EmptyPDFError):
        PyMuPDFParser().parse(b"%PDF-1.7")

    protected_document = _FakeDocument([_FakePage("secret")], needs_pass=True)
    _install_fake_fitz(monkeypatch, protected_document)
    with pytest.raises(PasswordProtectedPDFError):
        PyMuPDFParser().parse(b"%PDF-1.7")


def test_corrupt_pdf_is_mapped_to_safe_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_fitz = SimpleNamespace(
        open=lambda **_: (_ for _ in ()).throw(RuntimeError("damaged xref")),
    )
    original_import = importlib.import_module

    def fake_import(name: str) -> Any:
        return fake_fitz if name == "fitz" else original_import(name)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    with pytest.raises(CorruptPDFError, match="could not be parsed"):
        PyMuPDFParser().parse(b"%PDF-1.7")
