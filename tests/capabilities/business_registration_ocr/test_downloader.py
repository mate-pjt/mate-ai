from __future__ import annotations

import hashlib

import httpx
import pytest

from mate_ai.capabilities.business_registration_ocr.adapters.downloader import SecureDocumentDownloader
from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure


@pytest.mark.asyncio
async def test_download_streams_and_verifies_checksum(settings, png_bytes: bytes) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=png_bytes))
    ) as client:
        downloader = SecureDocumentDownloader(settings, client)

        result = await downloader.download("http://storage.local/document", hashlib.sha256(png_bytes).hexdigest())

    assert result == png_bytes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("url", "response", "category"),
    [
        ("http://blocked.local/document", httpx.Response(200, content=b"ok"), FailureCategory.UNSUPPORTED_ACTUAL_TYPE),
        (
            "http://storage.local/document",
            httpx.Response(302, headers={"location": "http://storage.local/next"}),
            FailureCategory.UNSUPPORTED_ACTUAL_TYPE,
        ),
        ("http://storage.local/document", httpx.Response(503), FailureCategory.ENGINE_UNAVAILABLE),
    ],
)
async def test_download_rejects_untrusted_redirect_and_retryable_storage_failure(
    settings, url, response, category
) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response)) as client:
        downloader = SecureDocumentDownloader(settings, client)
        with pytest.raises(OcrFailure) as captured:
            await downloader.download(url, "0" * 64)

    assert captured.value.category == category


@pytest.mark.asyncio
async def test_download_rejects_size_and_checksum_without_exposing_values(settings) -> None:
    oversized = b"x" * (settings.max_download_bytes + 1)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=oversized))
    ) as client:
        with pytest.raises(OcrFailure) as captured:
            await SecureDocumentDownloader(settings, client).download("http://storage.local/document", "0" * 64)
    assert captured.value.category == FailureCategory.DAMAGED_FILE

    body = b"safe"
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body))) as client:
        with pytest.raises(OcrFailure) as captured:
            await SecureDocumentDownloader(settings, client).download("http://storage.local/document", "0" * 64)
    assert captured.value.category == FailureCategory.CHECKSUM_MISMATCH
    assert "storage.local" not in str(captured.value)
    assert "0" * 64 not in str(captured.value)
