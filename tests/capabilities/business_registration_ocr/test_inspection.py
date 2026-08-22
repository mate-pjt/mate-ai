from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.processing.inspection import DocumentInspector
from mate_ai.settings import OcrSettings


def pdf_bytes(
    *,
    pages: int = 1,
    encrypted: bool = False,
    javascript: bool = False,
    unsafe_name: str | None = None,
) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    if encrypted:
        writer.encrypt("synthetic-password")
    if javascript:
        writer.add_js("this.print({bUI:false});")
    if unsafe_name == "EmbeddedFiles":
        writer.root_object[NameObject("/Names")] = DictionaryObject({NameObject("/EmbeddedFiles"): DictionaryObject()})
    if unsafe_name == "Launch":
        writer.root_object[NameObject("/OpenAction")] = DictionaryObject({NameObject("/S"): NameObject("/Launch")})
    if unsafe_name == "XFA":
        writer.root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/XFA"): DictionaryObject()})
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize(("fixture_name", "content_type"), [("png_bytes", "image/png"), ("jpeg_bytes", "image/jpeg")])
def test_decodes_synthetic_images(request, settings, fixture_name: str, content_type: str) -> None:
    body = request.getfixturevalue(fixture_name)

    prepared = DocumentInspector(settings).inspect(body, content_type)

    assert prepared.detected_content_type == content_type
    assert prepared.image.size == (300, 300)


def test_preserves_jpeg_exif_for_image_preprocessing(settings) -> None:
    source = Image.new("RGB", (300, 400))
    source.paste((240, 20, 20), (0, 0, 150, 200))
    source.paste((20, 240, 20), (150, 0, 300, 200))
    source.paste((20, 20, 240), (0, 200, 150, 400))
    source.paste((240, 240, 20), (150, 200, 300, 400))
    exif = Image.Exif()
    exif[274] = 6
    output = BytesIO()
    source.save(output, format="JPEG", quality=95, subsampling=0, exif=exif)

    prepared = DocumentInspector(settings).inspect(output.getvalue(), "image/jpeg")

    assert prepared.image.size == (300, 400)
    assert prepared.image.getexif().get(274) == 6


def test_renders_exactly_one_safe_pdf(settings) -> None:
    prepared = DocumentInspector(settings).inspect(pdf_bytes(), "application/pdf")

    assert prepared.detected_content_type == "application/pdf"
    assert prepared.page_count == 1
    assert prepared.image.width > 0


@pytest.mark.parametrize(
    "body",
    [
        pdf_bytes(pages=2),
        pdf_bytes(encrypted=True),
        pdf_bytes(javascript=True),
        pdf_bytes(unsafe_name="EmbeddedFiles"),
        pdf_bytes(unsafe_name="Launch"),
        pdf_bytes(unsafe_name="XFA"),
    ],
)
def test_rejects_multipage_encrypted_and_javascript_pdf(settings, body: bytes) -> None:
    with pytest.raises(OcrFailure) as captured:
        DocumentInspector(settings).inspect(body, "application/pdf")

    assert captured.value.category in {FailureCategory.DAMAGED_FILE, FailureCategory.UNSUPPORTED_ACTUAL_TYPE}


def test_rejects_wrong_declared_type_truncated_and_tiny_image(settings, png_bytes: bytes) -> None:
    with pytest.raises(OcrFailure) as wrong_type:
        DocumentInspector(settings).inspect(png_bytes, "image/jpeg")
    assert wrong_type.value.category == FailureCategory.UNSUPPORTED_ACTUAL_TYPE

    with pytest.raises(OcrFailure) as truncated:
        DocumentInspector(settings).inspect(png_bytes[:20], "image/png")
    assert truncated.value.category == FailureCategory.DAMAGED_FILE

    output = BytesIO()
    Image.new("RGB", (32, 32)).save(output, format="PNG")
    with pytest.raises(OcrFailure) as tiny:
        DocumentInspector(settings).inspect(output.getvalue(), "image/png")
    assert tiny.value.category == FailureCategory.UNSUPPORTED_ACTUAL_TYPE


def test_rejects_pixel_budget_before_full_image_decode(png_bytes: bytes) -> None:
    constrained = OcrSettings(
        environment="test",
        internal_token="t" * 32,
        minimum_confidence=0.8,
        max_image_pixels=100_000,
    )
    output = BytesIO()
    Image.new("RGB", (400, 400)).save(output, format="PNG")

    with pytest.raises(OcrFailure) as captured:
        DocumentInspector(constrained).inspect(output.getvalue(), "image/png")

    assert captured.value.category == FailureCategory.UNSUPPORTED_ACTUAL_TYPE
