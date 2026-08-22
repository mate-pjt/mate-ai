from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Protocol

from mate_ai.capabilities.business_registration_ocr.contracts import (
    BusinessRegistrationFields,
    ExtractedField,
    FailureCategory,
    OcrToken,
)
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure


class DocumentExtractor(Protocol):
    """문서 종류별 필수 필드를 OCR token에서 추출한다."""

    def extract(self, tokens: list[OcrToken], minimum_confidence: float) -> BusinessRegistrationFields: ...


class BusinessRegistrationExtractor:
    """사업자등록증 label 인접 token에서 수정 불가능한 핵심 세 필드를 정규화한다."""

    _LABELS = {
        "business_number": ("사업자등록번호", "등록번호"),
        "representative_name": ("대표자성명", "대표자"),
        "opening_date": ("개업연월일", "개업일자"),
    }
    _ALL_LABELS = ("사업자등록번호", "등록번호", "대표자성명", "대표자", "개업연월일", "개업일자")

    def extract(self, tokens: list[OcrToken], minimum_confidence: float) -> BusinessRegistrationFields:
        if not tokens:
            raise OcrFailure(FailureCategory.UNREADABLE)
        business_number = self._extract_field(tokens, self._LABELS["business_number"], self._normalize_business_number)
        representative_name = self._extract_field(tokens, self._LABELS["representative_name"], self._normalize_name)
        opening_date = self._extract_field(tokens, self._LABELS["opening_date"], self._normalize_date)
        fields = (business_number, representative_name, opening_date)
        if any(field.confidence < minimum_confidence for field in fields):
            raise OcrFailure(FailureCategory.LOW_CONFIDENCE)
        return BusinessRegistrationFields(
            business_number=business_number,
            representative_name=representative_name,
            opening_date=opening_date,
        )

    def _extract_field(
        self,
        tokens: list[OcrToken],
        labels: tuple[str, ...],
        normalize: Callable[[str], str | None],
    ) -> ExtractedField:
        labels_normalized = tuple(self._compact(label) for label in labels)
        for label_token in sorted(tokens, key=lambda token: (token.top, token.left)):
            compact_text = self._compact(label_token.text)
            matched = next((label for label in labels_normalized if label in compact_text), None)
            if matched is None:
                continue
            suffix = compact_text.split(matched, 1)[1].lstrip(":：")
            if suffix:
                normalized = normalize(suffix)
                if normalized is not None:
                    return ExtractedField(value=normalized, confidence=label_token.confidence)
            for candidate in self._nearby_candidates(label_token, tokens):
                if any(self._compact(label) in self._compact(candidate.text) for label in self._ALL_LABELS):
                    continue
                normalized = normalize(candidate.text)
                if normalized is not None:
                    return ExtractedField(
                        value=normalized, confidence=min(label_token.confidence, candidate.confidence)
                    )
        raise OcrFailure(FailureCategory.REQUIRED_FIELD_MISSING)

    @staticmethod
    def _nearby_candidates(label: OcrToken, tokens: Iterable[OcrToken]) -> list[OcrToken]:
        height = max(label.bottom - label.top, 1)
        candidates = [
            token
            for token in tokens
            if token is not label
            and (
                (token.left >= label.right - height and abs(token.center_y - label.center_y) <= height * 1.5)
                or (token.top >= label.bottom and token.top - label.bottom <= height * 3)
            )
        ]
        return sorted(
            candidates,
            key=lambda token: (
                0 if abs(token.center_y - label.center_y) <= height * 1.5 and token.left >= label.right - height else 1,
                abs(token.center_y - label.center_y) + max(token.left - label.right, 0),
            ),
        )

    @staticmethod
    def _compact(value: str) -> str:
        return re.sub(r"[\s\-().]", "", unicodedata.normalize("NFC", value)).strip()

    @staticmethod
    def _normalize_business_number(value: str) -> str | None:
        digits = re.sub(r"\D", "", value)
        if len(digits) != 10 or len(set(digits)) == 1:
            return None
        numbers = [int(character) for character in digits]
        weighted = sum(number * weight for number, weight in zip(numbers[:9], (1, 3, 7, 1, 3, 7, 1, 3, 5), strict=True))
        weighted += numbers[8] * 5 // 10
        return digits if (10 - weighted % 10) % 10 == numbers[9] else None

    @staticmethod
    def _normalize_date(value: str) -> str | None:
        normalized = unicodedata.normalize("NFC", value).strip()
        digits = re.sub(r"\D", "", normalized)
        if len(digits) == 8:
            candidate = digits
        else:
            match = re.fullmatch(r"\D*(\d{4})\D+(\d{1,2})\D+(\d{1,2})\D*", normalized)
            if match is None:
                return None
            year, month, day = (int(part) for part in match.groups())
            candidate = f"{year:04d}{month:02d}{day:02d}"
        if len(candidate) != 8:
            return None
        try:
            datetime.strptime(candidate, "%Y%m%d")
        except ValueError:
            return None
        return candidate

    @staticmethod
    def _normalize_name(value: str) -> str | None:
        normalized = " ".join(unicodedata.normalize("NFC", value).strip().split())
        if not 1 <= len(normalized) <= 50:
            return None
        if not all(character.isalpha() or character in {" ", "·", "."} for character in normalized):
            return None
        return normalized
