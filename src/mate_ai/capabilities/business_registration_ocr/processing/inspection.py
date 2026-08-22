from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Any

import pymupdf
from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.settings import OcrSettings


@dataclass(frozen=True)
class PreparedDocument:
    """실제 형식 검사와 안전한 decode를 통과한 한 페이지 이미지다."""

    image: Image.Image
    detected_content_type: str
    page_count: int


class DocumentInspector:
    """signature·parser·decode·자원 제한으로 OCR 전에 파일 형식을 확정한다."""

    _PDF_FORBIDDEN_NAMES = {"/JavaScript", "/JS", "/OpenAction", "/Launch", "/EmbeddedFiles", "/XFA"}

    def __init__(self, settings: OcrSettings) -> None:
        self._settings = settings

    def inspect(self, body: bytes, declared_content_type: str) -> PreparedDocument:
        if not body:
            raise OcrFailure(FailureCategory.DAMAGED_FILE)
        detected = self._detect_type(body)
        if detected != declared_content_type:
            raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)
        if detected == "application/pdf":
            return self._inspect_pdf(body)
        return self._inspect_image(body, detected)

    @staticmethod
    def _detect_type(body: bytes) -> str:
        if body.startswith(b"%PDF-"):
            return "application/pdf"
        if body.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if body.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)

    def _inspect_image(self, body: bytes, content_type: str) -> PreparedDocument:
        expected_format = "JPEG" if content_type == "image/jpeg" else "PNG"
        try:
            with Image.open(BytesIO(body)) as source:
                if source.format != expected_format:
                    raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)
                self._validate_dimensions(source.width, source.height, require_minimum=True)
                source.verify()
            with Image.open(BytesIO(body)) as source:
                image = source.copy()
                image.load()
        except OcrFailure:
            raise
        except (UnidentifiedImageError, OSError, ValueError):
            raise OcrFailure(FailureCategory.DAMAGED_FILE) from None
        return PreparedDocument(image, content_type, 1)

    def _inspect_pdf(self, body: bytes) -> PreparedDocument:
        try:
            reader = PdfReader(BytesIO(body), strict=True)
            if reader.is_encrypted:
                raise OcrFailure(FailureCategory.DAMAGED_FILE)
            if len(reader.pages) != 1:
                raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)
            self._reject_unsafe_pdf(reader)
            document = pymupdf.open(stream=body, filetype="pdf")
            try:
                if document.page_count != 1:
                    raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)
                page = document.load_page(0)
                scale = self._settings.render_dpi / 72
                projected_width = max(1, round(page.rect.width * scale))
                projected_height = max(1, round(page.rect.height * scale))
                self._validate_dimensions(projected_width, projected_height, require_minimum=False)
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                self._validate_dimensions(pixmap.width, pixmap.height, require_minimum=False)
                image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                image.load()
            finally:
                document.close()
        except OcrFailure:
            raise
        except Exception as exception:
            if isinstance(exception, (MemoryError, TimeoutError)):
                raise OcrFailure(FailureCategory.PROCESSING_TIMEOUT) from None
            raise OcrFailure(FailureCategory.DAMAGED_FILE) from None
        return PreparedDocument(image, "application/pdf", 1)

    def _reject_unsafe_pdf(self, reader: PdfReader) -> None:
        root = reader.trailer.get("/Root")
        if self._contains_forbidden_pdf_name(root, set(), 0):
            raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)

    def _contains_forbidden_pdf_name(
        self,
        value: Any,
        visited: set[tuple[int, int, int]],
        depth: int,
    ) -> bool:
        if depth > 40 or len(visited) > 10_000:
            raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)
        if isinstance(value, IndirectObject):
            identity = (id(value.pdf), value.idnum, value.generation)
            if identity in visited:
                return False
            visited.add(identity)
            return self._contains_forbidden_pdf_name(value.get_object(), visited, depth + 1)
        if isinstance(value, DictionaryObject):
            for key, child in value.items():
                if str(key) in self._PDF_FORBIDDEN_NAMES:
                    return True
                if isinstance(child, NameObject) and str(child) in {"/JavaScript", "/Launch"}:
                    return True
                if self._contains_forbidden_pdf_name(child, visited, depth + 1):
                    return True
        elif isinstance(value, ArrayObject):
            return any(self._contains_forbidden_pdf_name(child, visited, depth + 1) for child in value)
        return False

    def _validate_dimensions(self, width: int, height: int, *, require_minimum: bool) -> None:
        if (
            width > self._settings.max_image_dimension
            or height > self._settings.max_image_dimension
            or width * height > self._settings.max_image_pixels
            or (
                require_minimum
                and (width < self._settings.min_image_dimension or height < self._settings.min_image_dimension)
            )
        ):
            raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)
