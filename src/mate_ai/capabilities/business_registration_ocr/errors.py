from __future__ import annotations

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory


class OcrFailure(Exception):
    """민감한 원인 문자열을 담지 않고 안전한 실패 분류만 전달한다."""

    def __init__(self, category: FailureCategory) -> None:
        super().__init__(category.value)
        self.category = category
