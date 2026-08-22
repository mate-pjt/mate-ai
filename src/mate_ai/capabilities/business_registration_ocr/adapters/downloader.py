from __future__ import annotations

import hashlib
import hmac
from urllib.parse import urlsplit

import httpx

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.settings import OcrSettings


class SecureDocumentDownloader:
    """allowlist URL에서 redirect 없이 최대 10MB를 읽고 checksum을 재검증한다."""

    def __init__(self, settings: OcrSettings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    async def download(self, url: str, expected_sha256: str) -> bytes:
        self._validate_url(url)
        digest = hashlib.sha256()
        chunks: list[bytes] = []
        size = 0
        try:
            async with self._client.stream("GET", url, follow_redirects=False) as response:
                if 300 <= response.status_code < 400:
                    raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)
                if response.status_code >= 500 or response.status_code in {403, 408, 429}:
                    raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE)
                if response.status_code != 200:
                    raise OcrFailure(FailureCategory.DAMAGED_FILE)
                declared_length = response.headers.get("content-length")
                if declared_length is not None:
                    try:
                        parsed_length = int(declared_length)
                    except ValueError:
                        raise OcrFailure(FailureCategory.DAMAGED_FILE) from None
                    if parsed_length < 0 or parsed_length > self._settings.max_download_bytes:
                        raise OcrFailure(FailureCategory.DAMAGED_FILE)
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > self._settings.max_download_bytes:
                        raise OcrFailure(FailureCategory.DAMAGED_FILE)
                    digest.update(chunk)
                    chunks.append(chunk)
        except OcrFailure:
            raise
        except (httpx.TimeoutException, httpx.NetworkError):
            raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE) from None
        except (httpx.HTTPError, ValueError):
            raise OcrFailure(FailureCategory.INTERNAL_ERROR) from None
        if not hmac.compare_digest(digest.hexdigest(), expected_sha256):
            raise OcrFailure(FailureCategory.CHECKSUM_MISMATCH)
        return b"".join(chunks)

    def _validate_url(self, url: str) -> None:
        try:
            parsed = urlsplit(url)
        except ValueError:
            raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE) from None
        allowed_schemes = {"https"} | ({"http"} if self._settings.allow_http_download else set())
        if (
            parsed.scheme not in allowed_schemes
            or parsed.hostname is None
            or parsed.hostname.lower() not in self._settings.download_allowed_hosts
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            raise OcrFailure(FailureCategory.UNSUPPORTED_ACTUAL_TYPE)
