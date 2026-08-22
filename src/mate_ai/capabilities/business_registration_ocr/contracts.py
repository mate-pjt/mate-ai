from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def to_camel(value: str) -> str:
    head, *tail = value.split("_")
    return head + "".join(part.capitalize() for part in tail)


class ContractModel(BaseModel):
    """Spring과 공유하는 JSON 필드명을 camelCase로 고정한다."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class DocumentType(StrEnum):
    BUSINESS_REGISTRATION = "BUSINESS_REGISTRATION"


class ExecutionStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class FailureCategory(StrEnum):
    UNREADABLE = "UNREADABLE"
    REQUIRED_FIELD_MISSING = "REQUIRED_FIELD_MISSING"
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


class ExtractedField(ContractModel):
    value: str = Field(repr=False)
    confidence: float = Field(ge=0, le=1)


class BusinessRegistrationFields(ContractModel):
    business_number: ExtractedField
    representative_name: ExtractedField
    opening_date: ExtractedField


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
    duration_ms: int | None = Field(default=None, ge=0)
    result_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$", repr=False)
    fields: BusinessRegistrationFields | None = Field(default=None, repr=False)
    failure_category: FailureCategory | None = None
    retryable: bool = False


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
