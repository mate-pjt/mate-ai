from __future__ import annotations

import unicodedata

import pytest

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory, OcrToken
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.processing.extractor import BusinessRegistrationExtractor


def token(text: str, left: float, top: float, confidence: float = 0.95) -> OcrToken:
    return OcrToken(text=text, confidence=confidence, left=left, top=top, right=left + 100, bottom=top + 20)


def valid_tokens(confidence: float = 0.95) -> list[OcrToken]:
    return [
        token("사업자등록번호", 0, 0, confidence),
        token("100-00-00009", 130, 0, confidence),
        token("대표자", 0, 40, confidence),
        token("테 스 트", 130, 40, confidence),
        token("개업연월일", 0, 80, confidence),
        token("20260812", 130, 80, confidence),
    ]


def test_extracts_and_normalizes_three_required_fields() -> None:
    fields = BusinessRegistrationExtractor().extract(valid_tokens(), 0.8)

    assert fields.business_number.value == "1000000009"
    assert fields.representative_name.value == "테 스 트"
    assert fields.opening_date.value == "20260812"


@pytest.mark.parametrize(
    ("raw_date", "expected"),
    [
        ("2026년 8월 2일", "20260802"),
        ("2026-08-12", "20260812"),
        ("2026.08.12", "20260812"),
    ],
)
def test_normalizes_supported_opening_date_formats(raw_date: str, expected: str) -> None:
    tokens = valid_tokens()
    tokens[-1] = token(raw_date, 130, 80)

    fields = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert fields.opening_date.value == expected


def test_normalizes_representative_name_from_nfd_and_duplicate_whitespace() -> None:
    tokens = valid_tokens()
    tokens[3] = token(unicodedata.normalize("NFD", "  김   용찬  "), 130, 40)

    fields = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert fields.representative_name.value == "김 용찬"
    assert unicodedata.is_normalized("NFC", fields.representative_name.value)


def test_does_not_mistake_another_label_for_missing_representative_name() -> None:
    tokens = [item for item in valid_tokens() if item.text != "테 스 트"]

    with pytest.raises(OcrFailure) as captured:
        BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert captured.value.category == FailureCategory.REQUIRED_FIELD_MISSING


@pytest.mark.parametrize(
    ("tokens", "category"),
    [
        ([], FailureCategory.UNREADABLE),
        (valid_tokens()[:-1], FailureCategory.REQUIRED_FIELD_MISSING),
        (valid_tokens(0.79), FailureCategory.LOW_CONFIDENCE),
    ],
)
def test_rejects_unreadable_missing_and_low_confidence(tokens: list[OcrToken], category: FailureCategory) -> None:
    with pytest.raises(OcrFailure) as captured:
        BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert captured.value.category == category


def test_rejects_invalid_business_checksum_date_and_name() -> None:
    invalid_values = valid_tokens()
    invalid_values[1] = token("100-00-00008", 130, 0)
    invalid_values[3] = token("테스트123", 130, 40)
    invalid_values[5] = token("2026.02.30", 130, 80)

    with pytest.raises(OcrFailure) as captured:
        BusinessRegistrationExtractor().extract(invalid_values, 0.8)

    assert captured.value.category == FailureCategory.REQUIRED_FIELD_MISSING
