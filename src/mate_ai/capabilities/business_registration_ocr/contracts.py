from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def to_camel(value: str) -> str:
    head, *tail = value.split("_")
    return head + "".join(part.capitalize() for part in tail)


class ContractModel(BaseModel):
    """Spring과 공유하는 JSON 필드명을 camelCase로 고정한다."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class DocumentType(StrEnum):
    BUSINESS_REGISTRATION_CERTIFICATE = "BUSINESS_REGISTRATION_CERTIFICATE"


class DetectedDocumentKind(StrEnum):
    BUSINESS_REGISTRATION_CERTIFICATE = "BUSINESS_REGISTRATION_CERTIFICATE"
    BUSINESS_REGISTRATION_CARD = "BUSINESS_REGISTRATION_CARD"
    OTHER_DOCUMENT = "OTHER_DOCUMENT"
    UNDETERMINED = "UNDETERMINED"


class ExecutionStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class FailureCategory(StrEnum):
    UNREADABLE = "UNREADABLE"
    DOCUMENT_TYPE_UNDETERMINED = "DOCUMENT_TYPE_UNDETERMINED"
    DOCUMENT_TYPE_MISMATCH = "DOCUMENT_TYPE_MISMATCH"
    REQUIRED_FIELD_MISSING = "REQUIRED_FIELD_MISSING"
    INVALID_FIELD_FORMAT = "INVALID_FIELD_FORMAT"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    DAMAGED_FILE = "DAMAGED_FILE"
    UNSUPPORTED_ACTUAL_TYPE = "UNSUPPORTED_ACTUAL_TYPE"
    CHECKSUM_MISMATCH = "CHECKSUM_MISMATCH"
    PROCESSING_TIMEOUT = "PROCESSING_TIMEOUT"
    ENGINE_UNAVAILABLE = "ENGINE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"

    @property
    def retryable(self) -> bool:
        return self in {
            FailureCategory.PROCESSING_TIMEOUT,
            FailureCategory.ENGINE_UNAVAILABLE,
            FailureCategory.INTERNAL_ERROR,
        }


def _validate_document_failure_kind(
    failure_category: FailureCategory | None,
    detected_document_kind: DetectedDocumentKind | None,
) -> None:
    if (
        failure_category is FailureCategory.DOCUMENT_TYPE_UNDETERMINED
        and detected_document_kind is not DetectedDocumentKind.UNDETERMINED
    ):
        raise ValueError("문서 종류 미확정 실패는 미확정 문서 종류여야 합니다")
    if failure_category is FailureCategory.DOCUMENT_TYPE_MISMATCH and detected_document_kind not in {
        DetectedDocumentKind.BUSINESS_REGISTRATION_CARD,
        DetectedDocumentKind.OTHER_DOCUMENT,
    }:
        raise ValueError("문서 불일치는 사업자등록증명이 아닌 확정 문서 종류여야 합니다")


class OcrExecutionRequest(ContractModel):
    """민감값은 repr에서 제외하고 엄격한 내부 실행 계약만 허용한다."""

    ocr_job_id: UUID
    document_id: UUID
    version_id: UUID
    attempt: int = Field(ge=1, le=4)
    document_type: DocumentType
    download_url: str = Field(min_length=1, max_length=4096, repr=False)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", repr=False)
    content_type: str

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, value: str) -> str:
        if value not in {"application/pdf", "image/jpeg", "image/png"}:
            raise ValueError("지원하지 않는 declared MIME입니다")
        return value


class FieldExtractionStatus(StrEnum):
    EXTRACTED = "EXTRACTED"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    MISSING = "MISSING"
    INVALID_FORMAT = "INVALID_FORMAT"


class ExtractedField(ContractModel):
    value: str | None = Field(default=None, repr=False)
    confidence: float | None = Field(default=None, ge=0, le=1)
    status: FieldExtractionStatus

    @model_validator(mode="after")
    def validate_status_payload(self) -> ExtractedField:
        if self.status in {FieldExtractionStatus.EXTRACTED, FieldExtractionStatus.LOW_CONFIDENCE}:
            if self.value is None or self.confidence is None:
                raise ValueError("판독된 필드는 값과 confidence가 필요합니다")
        elif self.status is FieldExtractionStatus.MISSING:
            if self.value is not None or self.confidence is not None:
                raise ValueError("누락 필드는 값과 confidence를 가질 수 없습니다")
        elif self.value is not None:
            raise ValueError("형식 오류 필드는 정규화된 값을 가질 수 없습니다")
        return self


class BusinessRegistrationFields(ContractModel):
    business_number: ExtractedField
    company_name: ExtractedField
    representative_name: ExtractedField
    opening_date: ExtractedField
    business_address: ExtractedField
    issue_date: ExtractedField


class BusinessRegistrationAnalysis(ContractModel):
    """Provider와 wire가 공유하는 사업자등록증명 판독 결과다."""

    detected_document_kind: DetectedDocumentKind
    document_kind_confidence: float | None = Field(default=None, ge=0, le=1)
    fields: BusinessRegistrationFields
    status: ExecutionStatus
    failure_category: FailureCategory | None = None

    @model_validator(mode="after")
    def validate_status_and_failure(self) -> BusinessRegistrationAnalysis:
        if self.status is ExecutionStatus.SUCCEEDED and self.failure_category is not None:
            raise ValueError("성공한 문서 분석은 실패 사유를 가질 수 없습니다")
        if self.status is ExecutionStatus.FAILED and self.failure_category is None:
            raise ValueError("실패한 문서 분석에는 실패 사유가 필요합니다")
        if self.status is ExecutionStatus.SUCCEEDED:
            if self.detected_document_kind is not DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE:
                raise ValueError("성공한 문서 분석은 사업자등록증명이어야 합니다")
            if self.document_kind_confidence is None:
                raise ValueError("성공한 문서 분석에는 문서 종류 confidence가 필요합니다")
            if any(field.status is not FieldExtractionStatus.EXTRACTED for _, field in self.fields):
                raise ValueError("성공한 문서 분석의 모든 필드는 추출 완료 상태여야 합니다")
        _validate_document_failure_kind(self.failure_category, self.detected_document_kind)
        return self


class OcrExecutionResponse(ContractModel):
    """외부 로그에 넣지 않는 동기 OCR 결과 계약이다."""

    ocr_job_id: UUID
    document_id: UUID
    version_id: UUID
    sha256: str = Field(repr=False)
    status: ExecutionStatus
    detected_content_type: str | None = None
    page_count: int | None = None
    engine: str | None = None
    engine_version: str | None = None
    model_version: str | None = None
    detected_document_kind: DetectedDocumentKind | None = None
    document_kind_confidence: float | None = Field(default=None, ge=0, le=1)
    duration_ms: int | None = Field(default=None, ge=0)
    result_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$", repr=False)
    fields: BusinessRegistrationFields | None = Field(default=None, repr=False)
    failure_category: FailureCategory | None = None
    retryable: bool = False

    @model_validator(mode="after")
    def validate_result_shape(self) -> OcrExecutionResponse:
        if self.status is ExecutionStatus.SUCCEEDED:
            if self.failure_category is not None:
                raise ValueError("성공한 OCR 실행은 실패 사유를 가질 수 없습니다")
            if self.detected_document_kind is None or self.fields is None:
                raise ValueError("성공한 OCR 실행에는 문서 분석 결과가 필요합니다")
            if self.detected_document_kind is not DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE:
                raise ValueError("성공한 OCR 실행은 사업자등록증명이어야 합니다")
            if self.document_kind_confidence is None:
                raise ValueError("성공한 OCR 실행에는 문서 종류 confidence가 필요합니다")
            if any(field.status is not FieldExtractionStatus.EXTRACTED for _, field in self.fields):
                raise ValueError("성공한 OCR 실행의 모든 필드는 추출 완료 상태여야 합니다")
            if self.retryable:
                raise ValueError("성공한 OCR 실행은 재시도 대상일 수 없습니다")
        elif self.failure_category is None:
            raise ValueError("실패한 OCR 실행에는 실패 사유가 필요합니다")
        if self.failure_category is not None and self.retryable is not self.failure_category.retryable:
            raise ValueError("retryable은 실패 사유의 재시도 정책과 일치해야 합니다")
        has_content_result = self.fields is not None
        if has_content_result != (self.detected_document_kind is not None):
            raise ValueError("문서 종류와 필드 결과는 함께 존재해야 합니다")
        deterministic_content_failures = {
            FailureCategory.DOCUMENT_TYPE_UNDETERMINED,
            FailureCategory.DOCUMENT_TYPE_MISMATCH,
            FailureCategory.REQUIRED_FIELD_MISSING,
            FailureCategory.INVALID_FIELD_FORMAT,
            FailureCategory.LOW_CONFIDENCE,
        }
        if self.failure_category in deterministic_content_failures and not has_content_result:
            raise ValueError("결정적 문서 내용 실패에는 부분 분석 결과가 필요합니다")
        operational_failures = {
            FailureCategory.DAMAGED_FILE,
            FailureCategory.UNSUPPORTED_ACTUAL_TYPE,
            FailureCategory.CHECKSUM_MISMATCH,
            FailureCategory.PROCESSING_TIMEOUT,
            FailureCategory.ENGINE_UNAVAILABLE,
            FailureCategory.INTERNAL_ERROR,
        }
        if self.failure_category in operational_failures and has_content_result:
            raise ValueError("운영 실패는 문서 분석 결과를 가질 수 없습니다")
        if not has_content_result:
            if self.document_kind_confidence is not None or self.result_digest is not None:
                raise ValueError("분석 결과가 없는 실패는 confidence나 digest를 가질 수 없습니다")
        _validate_document_failure_kind(self.failure_category, self.detected_document_kind)
        return self


class OcrToken(BaseModel):
    """Paddle 결과 중 extractor가 필요한 문자열·위치·신뢰도만 보존한다."""

    text: str = Field(repr=False)
    confidence: float = Field(ge=0, le=1)
    left: float
    top: float
    right: float
    bottom: float

    @property
    def center_y(self) -> float:
        return (self.top + self.bottom) / 2
