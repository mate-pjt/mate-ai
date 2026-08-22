from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageFilter

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.processing.image_processing import DocumentImagePreprocessor


@pytest.mark.parametrize(
    ("orientation", "expected_size", "expected_corners"),
    [
        (6, (400, 300), ((20, 20, 240), (240, 20, 20), (240, 240, 20), (20, 240, 20))),
        (3, (300, 400), ((240, 240, 20), (20, 20, 240), (20, 240, 20), (240, 20, 20))),
        (8, (400, 300), ((20, 240, 20), (240, 240, 20), (240, 20, 20), (20, 20, 240))),
    ],
)
def test_normalizes_exif_orientation_before_quality_analysis(
    settings,
    orientation: int,
    expected_size: tuple[int, int],
    expected_corners: tuple[tuple[int, int, int], ...],
) -> None:
    source = _quadrant_image()
    exif = Image.Exif()
    exif[274] = orientation
    output = BytesIO()
    source.save(output, format="JPEG", quality=95, subsampling=0, exif=exif)

    with Image.open(BytesIO(output.getvalue())) as encoded:
        image = encoded.copy()
    processed = DocumentImagePreprocessor(settings).process(image)

    assert processed.image.mode == "RGB"
    assert processed.image.size == expected_size
    width, height = processed.image.size
    actual_corners = tuple(
        processed.image.getpixel(position)
        for position in (
            (width // 4, height // 4),
            (width * 3 // 4, height // 4),
            (width // 4, height * 3 // 4),
            (width * 3 // 4, height * 3 // 4),
        )
    )
    for actual, expected in zip(actual_corners, expected_corners, strict=True):
        assert all(abs(component - target) <= 10 for component, target in zip(actual, expected, strict=True))


def test_rejects_clearly_blurred_document_before_ocr(settings) -> None:
    sharp = _document_like_image()
    blurred = sharp.filter(ImageFilter.GaussianBlur(radius=5))

    sharp_result = DocumentImagePreprocessor(settings).process(sharp)
    with pytest.raises(OcrFailure) as captured:
        DocumentImagePreprocessor(settings).process(blurred)

    assert sharp_result.quality.sharpness_score >= settings.minimum_sharpness_score
    assert captured.value.category == FailureCategory.UNREADABLE


def _document_like_image() -> Image.Image:
    image = Image.new("RGB", (800, 1_000), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((75, 50, 725, 950), outline="black", width=4)
    for top in range(125, 900, 45):
        draw.rectangle((125, top, 675, top + 5), fill="black")
    return image


def _quadrant_image() -> Image.Image:
    image = Image.new("RGB", (300, 400))
    image.paste((240, 20, 20), (0, 0, 150, 200))
    image.paste((20, 240, 20), (150, 0, 300, 200))
    image.paste((20, 20, 240), (0, 200, 150, 400))
    image.paste((240, 240, 20), (150, 200, 300, 400))
    draw = ImageDraw.Draw(image)
    draw.rectangle((145, 0, 155, 400), fill="black")
    draw.rectangle((0, 195, 300, 205), fill="black")
    return image
