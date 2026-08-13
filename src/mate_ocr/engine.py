from __future__ import annotations

from typing import Protocol

from PIL import Image

from mate_ocr.models import OcrToken


class OcrEngine(Protocol):
    """OCR vendor 결과를 Mate의 위치 token 계약으로 격리한다."""

    name: str
    engine_version: str
    model_version: str

    def load(self) -> None: ...

    def recognize(self, image: Image.Image) -> list[OcrToken]: ...


class UnconfiguredOcrEngine:
    """실제 Paddle adapter가 조립되지 않은 실행을 readiness 단계에서 안전하게 막는다."""

    name = "paddleocr"
    engine_version = "unconfigured"
    model_version = "unconfigured"

    def load(self) -> None:
        raise RuntimeError("Paddle OCR engine is not configured")

    def recognize(self, image: Image.Image) -> list[OcrToken]:
        raise RuntimeError("Paddle OCR engine is not configured")
