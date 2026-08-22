from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from mate_ai.settings import OcrSettings


@pytest.fixture
def settings() -> OcrSettings:
    return OcrSettings(
        environment="test",
        provider="paddle",
        internal_token="t" * 32,
        download_allowed_hosts=frozenset({"storage.local"}),
        allow_http_download=True,
        minimum_confidence=0.8,
    )


@pytest.fixture
def png_bytes() -> bytes:
    output = BytesIO()
    image = _document_like_image()
    image.save(output, format="PNG")
    return output.getvalue()


@pytest.fixture
def jpeg_bytes() -> bytes:
    output = BytesIO()
    image = _document_like_image()
    image.save(output, format="JPEG")
    return output.getvalue()


def _document_like_image() -> Image.Image:
    image = Image.new("RGB", (300, 300), color="white")
    draw = ImageDraw.Draw(image)
    for top in range(25, 280, 25):
        draw.rectangle((25, top, 275, top + 3), fill="black")
    return image
