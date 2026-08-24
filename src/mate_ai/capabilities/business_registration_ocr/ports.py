from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from PIL import Image

from mate_ai.capabilities.business_registration_ocr.contracts import BusinessRegistrationAnalysis, OcrToken


class DocumentDownloader(Protocol):
    """허용된 일회성 URL에서 checksum이 일치하는 문서 bytes를 얻는다."""

    async def download(self, url: str, expected_sha256: str) -> bytes: ...


class OcrEngine(Protocol):
    """OCR vendor 결과를 Mate의 위치 token 계약으로 격리한다."""

    name: str
    engine_version: str
    model_version: str

    def load(self) -> None: ...

    def recognize(self, image: Image.Image) -> list[OcrToken]: ...


@dataclass(frozen=True)
class OcrProcessingResult:
    """기술적으로 완료된 worker 실행과 그 안의 독립적인 문서 판독 결과다."""

    detected_content_type: str
    page_count: int
    engine: str
    engine_version: str
    model_version: str
    analysis: BusinessRegistrationAnalysis


class OcrWorker(Protocol):
    """Application이 사용하는 격리 worker의 lifecycle과 실행 계약이다."""

    @property
    def ready(self) -> bool: ...

    @property
    def worker_pid(self) -> int | None: ...

    async def start(self) -> bool: ...

    async def wait_until_ready(self, timeout_seconds: float) -> bool: ...

    async def execute(self, body: bytes, content_type: str) -> OcrProcessingResult: ...

    async def close(self) -> None: ...
