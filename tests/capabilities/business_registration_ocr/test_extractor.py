from __future__ import annotations

import unicodedata

import pytest
from pydantic import ValidationError

from mate_ai.capabilities.business_registration_ocr.contracts import (
    DetectedDocumentKind,
    ExecutionStatus,
    ExtractedField,
    FailureCategory,
    FieldExtractionStatus,
    OcrToken,
)
from mate_ai.capabilities.business_registration_ocr.processing.extractor import BusinessRegistrationExtractor


def token(text: str, left: float, top: float, confidence: float = 0.95, width: float = 100) -> OcrToken:
    return OcrToken(text=text, confidence=confidence, left=left, top=top, right=left + width, bottom=top + 20)


def valid_tokens(confidence: float = 0.95) -> list[OcrToken]:
    return [
        token("사업자등록증명", 0, 0, confidence),
        token("사업자등록번호", 0, 40, confidence),
        token("100-00-00009", 130, 40, confidence),
        token("대표자", 0, 80, confidence),
        token("테 스 트", 130, 80, confidence),
        token("개업연월일", 0, 120, confidence),
        token("20260812", 130, 120, confidence),
        token("발급일", 0, 160, confidence),
        token("20260820", 130, 160, confidence),
    ]


def test_extracts_exact_certificate_and_normalizes_four_required_fields() -> None:
    result = BusinessRegistrationExtractor().extract(valid_tokens(), 0.8)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.failure_category is None
    assert result.detected_document_kind is DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE
    assert result.document_kind_confidence == 0.95
    assert result.fields.business_number.value == "1000000009"
    assert result.fields.representative_name.value == "테 스 트"
    assert result.fields.opening_date.value == "20260812"
    assert result.fields.issue_date.value == "20260820"
    assert all(field.status is FieldExtractionStatus.EXTRACTED for _, field in result.fields)


def test_missing_business_number_never_reuses_corporate_registration_number() -> None:
    tokens = [
        item
        for item in valid_tokens()
        if item.text not in {"사업자등록번호", "100-00-00009"}
    ]
    tokens.extend(
        (
            token("법인등록번호", 0, 40),
            token("100-00-00009", 130, 40),
        )
    )

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.business_number.value is None
    assert result.fields.business_number.status is FieldExtractionStatus.MISSING


def test_accepts_short_business_number_label_with_a_separate_value() -> None:
    tokens = valid_tokens()
    tokens[1] = token("등록번호", 0, 40)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.fields.business_number.value == "1000000009"


def test_accepts_business_number_label_and_value_in_the_same_token() -> None:
    tokens = [item for item in valid_tokens() if item.text != "100-00-00009"]
    tokens[1] = token("사업자등록번호: 100-00-00009", 0, 40, width=230)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.fields.business_number.value == "1000000009"


@pytest.mark.parametrize(
    "misleading_token",
    [
        "등록번호안내:100-00-00009",
        "사업자등록번호안내:100-00-00009",
    ],
)
def test_business_number_label_prefix_with_intervening_text_is_not_evidence(
    misleading_token: str,
) -> None:
    tokens = [
        item
        for item in valid_tokens()
        if item.text not in {"사업자등록번호", "100-00-00009"}
    ]
    tokens.append(token(misleading_token, 0, 40, width=260))

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.business_number.status is FieldExtractionStatus.MISSING


def test_issue_date_label_prefix_with_intervening_text_is_not_evidence() -> None:
    tokens = [
        item
        for item in valid_tokens()
        if item.text not in {"발급일", "20260820"}
    ]
    tokens.append(token("발급일자료:2026-08-20", 0, 160, width=260))

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.issue_date.status is FieldExtractionStatus.MISSING


def test_explicit_colon_with_malformed_business_number_is_invalid_format() -> None:
    tokens = [
        item
        for item in valid_tokens()
        if item.text not in {"사업자등록번호", "100-00-00009"}
    ]
    tokens.append(token("사업자등록번호: 유효하지않음", 0, 40, width=260))

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.INVALID_FIELD_FORMAT
    assert result.fields.business_number.status is FieldExtractionStatus.INVALID_FORMAT


@pytest.mark.parametrize("representative_label", ["대표자", "대표자성명"])
def test_accepts_representative_label_aliases(representative_label: str) -> None:
    tokens = valid_tokens()
    tokens[3] = token(representative_label, 0, 80)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.fields.representative_name.value == "테 스 트"


def test_accepts_representative_label_and_value_in_the_same_token() -> None:
    tokens = [item for item in valid_tokens() if item.text != "테 스 트"]
    tokens[3] = token("대표자성명: 홍길동", 0, 80, width=230)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.fields.representative_name.value == "홍길동"


@pytest.mark.parametrize(
    "title_tokens",
    [
        [token("사업자 등록 증명", 0, 0)],
        [token("사업자등록", 0, 0), token("증명", 110, 0)],
    ],
)
def test_accepts_normal_spacing_and_same_line_title_token_splits(title_tokens: list[OcrToken]) -> None:
    result = BusinessRegistrationExtractor().extract([*title_tokens, *valid_tokens()[1:]], 0.8)

    assert result.detected_document_kind is DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE
    assert result.status is ExecutionStatus.SUCCEEDED


def test_uses_actual_title_evidence_confidence_without_copying_it_to_fields() -> None:
    tokens = valid_tokens()
    tokens[0] = token("사업자등록증명", 0, 0, 0.82)
    tokens[2] = token("100-00-00009", 130, 40, 0.91)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.document_kind_confidence == 0.82
    assert result.fields.business_number.confidence == 0.91
    assert result.fields.representative_name.confidence == 0.95


def test_never_promotes_business_registration_card_to_certificate() -> None:
    tokens = valid_tokens()
    tokens[0] = token("사업자 등록증", 0, 0)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.detected_document_kind is DetectedDocumentKind.BUSINESS_REGISTRATION_CARD
    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.DOCUMENT_TYPE_MISMATCH


def test_does_not_join_title_tokens_from_different_lines() -> None:
    tokens = valid_tokens()[1:]
    tokens[:0] = [token("사업자등록", 0, 0), token("증명", 0, 40)]

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.detected_document_kind is DetectedDocumentKind.OTHER_DOCUMENT
    assert result.status is ExecutionStatus.FAILED


@pytest.mark.parametrize(
    ("raw_date", "expected"),
    [
        ("2026년 8월 2일", "20260802"),
        ("2026-08-12", "20260812"),
        ("2026.08.12", "20260812"),
    ],
)
def test_normalizes_supported_date_formats(raw_date: str, expected: str) -> None:
    tokens = valid_tokens()
    tokens[-1] = token(raw_date, 130, 160)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.fields.issue_date.value == expected


def test_normalizes_representative_name_from_nfd_and_duplicate_whitespace() -> None:
    tokens = valid_tokens()
    tokens[4] = token(unicodedata.normalize("NFD", "  김   용찬  "), 130, 80)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.fields.representative_name.value == "김 용찬"
    assert unicodedata.is_normalized("NFC", result.fields.representative_name.value)


def test_preserves_safe_low_confidence_value_but_fails_execution() -> None:
    tokens = valid_tokens()
    tokens[-1] = token("20260820", 130, 160, 0.79)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.LOW_CONFIDENCE
    assert result.fields.issue_date.value == "20260820"
    assert result.fields.issue_date.confidence == 0.79
    assert result.fields.issue_date.status is FieldExtractionStatus.LOW_CONFIDENCE


def test_returns_all_field_states_instead_of_raising_on_partial_read() -> None:
    tokens = valid_tokens()
    tokens = [item for item in tokens if item.text != "테 스 트"]
    tokens[-1] = token("2026.02.30", 130, 160)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.business_number.status is FieldExtractionStatus.EXTRACTED
    assert result.fields.representative_name.status is FieldExtractionStatus.MISSING
    assert result.fields.issue_date.value is None
    assert result.fields.issue_date.status is FieldExtractionStatus.INVALID_FORMAT


def test_reports_missing_when_no_value_candidate_exists() -> None:
    tokens = [item for item in valid_tokens() if item.text not in {"발급일", "20260820"}]

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.issue_date.value is None
    assert result.fields.issue_date.confidence is None
    assert result.fields.issue_date.status is FieldExtractionStatus.MISSING


def test_missing_opening_date_never_reuses_issue_date_from_the_next_field_row() -> None:
    tokens = [item for item in valid_tokens() if item.text != "20260812"]

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.opening_date.value is None
    assert result.fields.opening_date.status is FieldExtractionStatus.MISSING
    assert result.fields.issue_date.value == "20260820"
    assert result.fields.issue_date.status is FieldExtractionStatus.EXTRACTED


def test_missing_opening_date_never_reuses_issue_date_from_the_right_column() -> None:
    tokens = [item for item in valid_tokens() if item.text not in {"20260812", "발급일", "20260820"}]
    tokens.extend(
        (
            token("발급일", 300, 120),
            token("2026-08-20", 430, 120),
        )
    )

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.opening_date.value is None
    assert result.fields.opening_date.status is FieldExtractionStatus.MISSING
    assert result.fields.issue_date.value == "20260820"
    assert result.fields.issue_date.status is FieldExtractionStatus.EXTRACTED


@pytest.mark.parametrize("company_label", ["상호(법인명)", "회사명"])
def test_missing_representative_never_reuses_company_name_from_the_next_unknown_row(company_label: str) -> None:
    tokens = [item for item in valid_tokens() if item.text != "테 스 트"]
    tokens = [
        item.model_copy(update={"top": item.top + 40, "bottom": item.bottom + 40})
        if item.top >= 120
        else item
        for item in tokens
    ]
    tokens.extend(
        (
            token(company_label, 0, 120),
            token("주식회사 테스트", 130, 120),
        )
    )

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.representative_name.value is None
    assert result.fields.representative_name.status is FieldExtractionStatus.MISSING


@pytest.mark.parametrize("other_column_label", ["상호", "상호(법인명)", "사업장 주소", "업태", "종목"])
def test_missing_representative_never_reuses_a_same_row_non_target_column(
    other_column_label: str,
) -> None:
    tokens = [item for item in valid_tokens() if item.text != "테 스 트"]
    tokens.extend(
        (
            token(other_column_label, 300, 80),
            token("주식회사 테스트", 430, 80),
        )
    )

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.representative_name.value is None
    assert result.fields.representative_name.status is FieldExtractionStatus.MISSING


def test_representative_value_equal_to_a_non_target_label_is_still_extracted() -> None:
    tokens = valid_tokens()
    tokens[4] = token("상호", 130, 80)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.fields.representative_name.value == "상호"


def test_missing_issue_date_never_reuses_date_from_the_next_unknown_row() -> None:
    tokens = [item for item in valid_tokens() if item.text != "20260820"]
    tokens.extend(
        (
            token("처리일자", 0, 200),
            token("2026-08-25", 130, 200),
        )
    )

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert result.fields.issue_date.value is None
    assert result.fields.issue_date.status is FieldExtractionStatus.MISSING


def test_supports_a_value_laid_out_directly_below_its_label() -> None:
    tokens = [item for item in valid_tokens() if item.text != "테 스 트"]
    tokens.append(token("김 용찬", 130, 105))

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.fields.representative_name.value == "김 용찬"


def test_extractor_owns_the_configured_document_confidence_threshold() -> None:
    tokens = valid_tokens()
    tokens[0] = token("사업자등록증명", 0, 0, 0.81)

    accepted = BusinessRegistrationExtractor().extract(tokens, 0.8)
    rejected = BusinessRegistrationExtractor().extract(tokens, 0.82)

    assert accepted.status is ExecutionStatus.SUCCEEDED
    assert rejected.status is ExecutionStatus.FAILED
    assert rejected.failure_category is FailureCategory.LOW_CONFIDENCE


@pytest.mark.parametrize(
    ("title", "kind", "category"),
    [
        ("납세증명서", DetectedDocumentKind.OTHER_DOCUMENT, FailureCategory.DOCUMENT_TYPE_MISMATCH),
        ("일반 안내문", DetectedDocumentKind.UNDETERMINED, FailureCategory.DOCUMENT_TYPE_UNDETERMINED),
    ],
)
def test_distinguishes_other_document_from_undetermined_title(
    title: str,
    kind: DetectedDocumentKind,
    category: FailureCategory,
) -> None:
    tokens = valid_tokens()
    tokens[0] = token(title, 0, 0)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.detected_document_kind is kind
    assert result.failure_category is category


def test_distinguishes_empty_ocr_from_readable_text_with_unknown_title() -> None:
    empty = BusinessRegistrationExtractor().extract([], 0.8)
    unknown_title = BusinessRegistrationExtractor().extract([token("일반 안내문", 0, 0)], 0.8)

    assert empty.detected_document_kind is DetectedDocumentKind.UNDETERMINED
    assert empty.failure_category is FailureCategory.UNREADABLE
    assert unknown_title.failure_category is FailureCategory.DOCUMENT_TYPE_UNDETERMINED


@pytest.mark.parametrize(
    "field",
    [
        {"value": None, "confidence": 0.95, "status": FieldExtractionStatus.EXTRACTED},
        {"value": "정규화값", "confidence": None, "status": FieldExtractionStatus.LOW_CONFIDENCE},
        {"value": "정규화값", "confidence": None, "status": FieldExtractionStatus.MISSING},
        {"value": "정규화값", "confidence": 0.95, "status": FieldExtractionStatus.INVALID_FORMAT},
    ],
)
def test_extracted_field_rejects_contradictory_status_payload(field: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ExtractedField.model_validate(field)


def test_document_mismatch_wins_over_field_problems_and_low_confidence() -> None:
    result = BusinessRegistrationExtractor().extract([token("사업자등록증", 0, 0, 0.5)], 0.8)

    assert result.failure_category is FailureCategory.DOCUMENT_TYPE_MISMATCH
    assert all(field.status is FieldExtractionStatus.MISSING for _, field in result.fields)


def test_invalid_format_wins_over_low_confidence_when_no_field_is_missing() -> None:
    tokens = valid_tokens(0.79)
    tokens[2] = token("100-00-00008", 130, 40, 0.95)

    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.failure_category is FailureCategory.INVALID_FIELD_FORMAT
    assert result.fields.business_number.status is FieldExtractionStatus.INVALID_FORMAT
    assert result.fields.opening_date.status is FieldExtractionStatus.LOW_CONFIDENCE
