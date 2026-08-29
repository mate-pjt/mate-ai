from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Protocol

from mate_ai.capabilities.business_registration_ocr.contracts import (
    BusinessRegistrationAnalysis,
    BusinessRegistrationFields,
    DetectedDocumentKind,
    ExecutionStatus,
    ExtractedField,
    FailureCategory,
    FieldExtractionStatus,
    OcrToken,
)


class DocumentExtractor(Protocol):
    """OCR token에서 사업자등록증명 판독 결과를 계산한다."""

    def extract(self, tokens: list[OcrToken], minimum_confidence: float) -> BusinessRegistrationAnalysis: ...


class BusinessRegistrationExtractor:
    """문서 종류와 사업자등록증명의 법적 기본정보를 provider 중립적으로 판독한다."""

    _LABELS = {
        "business_number": ("사업자등록번호", "등록번호"),
        "company_name": ("상호(법인명)", "회사명", "법인명", "상호"),
        "representative_name": ("대표자성명", "대표자"),
        "opening_date": ("개업연월일", "개업일자"),
        "business_address": ("사업장 소재지", "사업장 주소"),
        "issue_date": ("발급일", "발급일자"),
    }
    _ALL_LABELS = tuple(label for labels in _LABELS.values() for label in labels)
    _NON_TARGET_TABLE_LABELS = (
        "법인등록번호",
        "주소",
        "사업의 종류",
        "업태",
        "종목",
        "전화번호",
        "전자우편주소",
    )
    _CERTIFICATE_TITLE = "사업자등록증명"
    _CARD_TITLE = "사업자등록증"

    def extract(self, tokens: list[OcrToken], minimum_confidence: float) -> BusinessRegistrationAnalysis:
        document_kind, document_confidence = self._detect_document_kind(tokens)
        business_number = self._extract_field(tokens, self._LABELS["business_number"], self._normalize_business_number)
        company_name = self._extract_field(
            tokens,
            self._LABELS["company_name"],
            self._normalize_company_name,
            join_row_tokens=True,
            include_continuation_rows=True,
        )
        representative_name = self._extract_field(tokens, self._LABELS["representative_name"], self._normalize_name)
        opening_date = self._extract_field(tokens, self._LABELS["opening_date"], self._normalize_date)
        business_address = self._extract_field(
            tokens,
            self._LABELS["business_address"],
            self._normalize_business_address,
            join_row_tokens=True,
            include_continuation_rows=True,
        )
        issue_date = self._extract_field(tokens, self._LABELS["issue_date"], self._normalize_date)
        fields = BusinessRegistrationFields(
            business_number=business_number,
            company_name=company_name,
            representative_name=representative_name,
            opening_date=opening_date,
            business_address=business_address,
            issue_date=issue_date,
        )
        fields = BusinessRegistrationFields(
            **{
                name: self._with_confidence_status(field, minimum_confidence)
                for name, field in fields
            }
        )
        failure_category = self._failure_category(
            document_kind,
            document_confidence,
            fields,
            minimum_confidence,
            has_readable_tokens=any(token.text.strip() for token in tokens),
        )
        return BusinessRegistrationAnalysis(
            detected_document_kind=document_kind,
            document_kind_confidence=document_confidence,
            fields=fields,
            status=ExecutionStatus.SUCCEEDED if failure_category is None else ExecutionStatus.FAILED,
            failure_category=failure_category,
        )

    def _detect_document_kind(self, tokens: list[OcrToken]) -> tuple[DetectedDocumentKind, float | None]:
        ordered = sorted(tokens, key=lambda token: (token.top, token.left))
        for phrase, kind in (
            (self._CERTIFICATE_TITLE, DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE),
            (self._CARD_TITLE, DetectedDocumentKind.BUSINESS_REGISTRATION_CARD),
        ):
            evidence = self._find_title_evidence(ordered, phrase)
            if evidence:
                return kind, min(token.confidence for token in evidence)
        other_title_evidence = [token for token in ordered if self._looks_like_other_document_title(token.text)]
        if other_title_evidence:
            evidence = max(other_title_evidence, key=lambda token: token.confidence)
            return DetectedDocumentKind.OTHER_DOCUMENT, evidence.confidence
        return DetectedDocumentKind.UNDETERMINED, None

    def _find_title_evidence(self, tokens: list[OcrToken], phrase: str) -> list[OcrToken]:
        compact_phrase = self._compact(phrase)
        for index, token in enumerate(tokens):
            combined = ""
            evidence: list[OcrToken] = []
            base_height = max(token.bottom - token.top, 1)
            for candidate in tokens[index : index + 4]:
                if evidence and abs(candidate.center_y - evidence[0].center_y) > base_height * 1.5:
                    break
                combined += self._compact(candidate.text)
                evidence.append(candidate)
                if combined == compact_phrase:
                    return evidence
                if not compact_phrase.startswith(combined):
                    break
        return []

    @classmethod
    def _looks_like_other_document_title(cls, value: str) -> bool:
        compact = cls._compact(value)
        return any(marker in compact for marker in ("증명서", "증명", "확인서", "등록증"))

    def _extract_field(
        self,
        tokens: list[OcrToken],
        labels: tuple[str, ...],
        normalize: Callable[[str], str | None],
        *,
        join_row_tokens: bool = False,
        include_continuation_rows: bool = False,
    ) -> ExtractedField:
        invalid_candidate: ExtractedField | None = None
        for label_token in sorted(tokens, key=lambda token: (token.top, token.left)):
            if self._is_non_target_table_label(label_token.text):
                continue
            matched, normalized_suffix, invalid_suffix = self._match_field_label(
                label_token.text,
                labels,
                normalize,
            )
            if not matched:
                continue
            if normalized_suffix is not None:
                suffix_tokens: list[OcrToken] = []
                if join_row_tokens:
                    suffix_candidate = self._nearest_value_candidates(
                        label_token,
                        tokens,
                        join_row_tokens=True,
                        include_continuation_rows=include_continuation_rows,
                        inline_value_left=self._inline_value_left(label_token),
                    )
                    if suffix_candidate is not None:
                        suffix_tokens = suffix_candidate[0]
                combined = " ".join(
                    (normalized_suffix, *(token.text.strip() for token in suffix_tokens)),
                )
                normalized = normalize(combined)
                confidence = min([label_token.confidence, *(token.confidence for token in suffix_tokens)])
                if normalized is None:
                    invalid_candidate = ExtractedField(
                        confidence=confidence,
                        status=FieldExtractionStatus.INVALID_FORMAT,
                    )
                    continue
                return ExtractedField(
                    value=normalized,
                    confidence=confidence,
                    status=FieldExtractionStatus.EXTRACTED,
                )
            if invalid_suffix:
                invalid_candidate = ExtractedField(
                    confidence=label_token.confidence,
                    status=FieldExtractionStatus.INVALID_FORMAT,
                )
            candidate = self._nearest_value_candidates(
                label_token,
                tokens,
                join_row_tokens=join_row_tokens,
                include_continuation_rows=include_continuation_rows,
                inline_value_left=None,
            )
            if candidate is None:
                continue
            value_tokens, same_row = candidate
            normalized = normalize(" ".join(token.text.strip() for token in value_tokens))
            confidence = min(label_token.confidence, *(token.confidence for token in value_tokens))
            if normalized is not None:
                return ExtractedField(
                    value=normalized,
                    confidence=confidence,
                    status=FieldExtractionStatus.EXTRACTED,
                )
            if same_row and invalid_candidate is None:
                invalid_candidate = ExtractedField(
                    confidence=confidence,
                    status=FieldExtractionStatus.INVALID_FORMAT,
                )
        return invalid_candidate or ExtractedField(status=FieldExtractionStatus.MISSING)

    @classmethod
    def _field_boundaries(
        cls,
        current: OcrToken,
        boundary_tokens: Iterable[OcrToken],
    ) -> tuple[float | None, float | None]:
        known_labels = list(boundary_tokens)
        following_rows = [
            token.top
            for token in known_labels
            if token.top > current.top
        ]
        height = max(current.bottom - current.top, 1)
        following_columns = [
            token.left
            for token in known_labels
            if token.left > current.left and abs(token.center_y - current.center_y) <= height * 1.5
        ]
        return min(following_rows, default=None), min(following_columns, default=None)

    @classmethod
    def _match_field_label(
        cls,
        value: str,
        labels: tuple[str, ...],
        normalize: Callable[[str], str | None],
    ) -> tuple[bool, str | None, bool]:
        normalized_value = unicodedata.normalize("NFC", value).strip()
        compact = cls._compact(normalized_value)
        label_and_suffix = re.split(r"[:：]", normalized_value, maxsplit=1)
        for label in sorted((cls._compact(label) for label in labels), key=len, reverse=True):
            if compact == label:
                return True, None, False
            if len(label_and_suffix) != 2 or cls._compact(label_and_suffix[0]) != label:
                continue
            suffix = label_and_suffix[1].strip()
            normalized = normalize(suffix) if suffix else None
            if normalized is not None:
                return True, normalized, False
            return True, None, True
        return False, None, False

    @classmethod
    def _is_target_table_label(cls, value: str) -> bool:
        compact = cls._compact(value).strip(":：")
        return compact in {cls._compact(label) for label in cls._ALL_LABELS}

    @classmethod
    def _is_non_target_table_label(cls, value: str) -> bool:
        compact = cls._compact(value).strip(":：")
        return compact in {cls._compact(label) for label in cls._NON_TARGET_TABLE_LABELS}

    @classmethod
    def _table_boundary_tokens(
        cls,
        current: OcrToken,
        tokens: list[OcrToken],
    ) -> list[OcrToken]:
        current_height = max(current.bottom - current.top, 1)
        boundaries: list[OcrToken] = []
        for candidate in tokens:
            if candidate is current:
                continue
            if cls._is_target_table_label(candidate.text):
                boundaries.append(candidate)
                continue
            if not cls._is_non_target_table_label(candidate.text):
                continue
            candidate_height = max(candidate.bottom - candidate.top, 1)
            right_neighbors = [
                other
                for other in tokens
                if other is not candidate
                and other.left >= candidate.right - candidate_height
                and abs(other.center_y - candidate.center_y) <= candidate_height * 1.5
            ]
            nearest_right = min(right_neighbors, key=lambda other: other.left, default=None)
            has_paired_value = (
                nearest_right is not None
                and not cls._is_target_table_label(nearest_right.text)
                and not cls._is_non_target_table_label(nearest_right.text)
            )
            below_current = candidate.top >= current.bottom
            independent_right_column = (
                candidate.left >= current.right + current_height * 3
                and abs(candidate.center_y - current.center_y) <= current_height * 1.5
            )
            if has_paired_value and (below_current or independent_right_column):
                boundaries.append(candidate)
        return boundaries

    @classmethod
    def _nearest_value_candidates(
        cls,
        label: OcrToken,
        tokens: Iterable[OcrToken],
        *,
        join_row_tokens: bool,
        include_continuation_rows: bool,
        inline_value_left: float | None,
    ) -> tuple[list[OcrToken], bool] | None:
        """같은 셀 또는 바로 다음 행의 명확한 후보만 현재 label에 귀속한다."""
        token_list = list(tokens)
        boundary_tokens = cls._table_boundary_tokens(label, token_list)
        boundary_ids = {id(token) for token in boundary_tokens}
        next_row_top, next_column_left = cls._field_boundaries(label, boundary_tokens)
        candidates = [
            candidate
            for candidate in cls._nearby_candidates(label, token_list)
            if id(candidate) not in boundary_ids
            and candidate.center_y >= label.top
            and (next_row_top is None or candidate.top < next_row_top)
            and (next_column_left is None or candidate.left < next_column_left)
        ]
        height = max(label.bottom - label.top, 1)
        same_row_candidates = [
            candidate
            for candidate in candidates
            if abs(candidate.center_y - label.center_y) <= height * 1.5
            and candidate.left >= label.right - height
        ]
        if inline_value_left is not None:
            ordered_same_row = sorted(same_row_candidates, key=lambda candidate: (candidate.left, candidate.top))
            if not include_continuation_rows:
                return ordered_same_row, True
            continuation = cls._continuation_value_candidates(
                label,
                ordered_same_row,
                candidates,
                value_column_left=inline_value_left,
            )
            return [*ordered_same_row, *continuation], True
        if same_row_candidates:
            anchor = min(
                same_row_candidates,
                key=lambda candidate: (abs(candidate.center_y - label.center_y), candidate.top, candidate.left),
            )
            same_row = [
                candidate
                for candidate in same_row_candidates
                if abs(candidate.center_y - anchor.center_y) <= height * 0.75
            ]
            ordered_same_row = sorted(same_row, key=lambda candidate: (candidate.left, candidate.top))
            if not join_row_tokens:
                return ordered_same_row[:1], True
            if not include_continuation_rows:
                return ordered_same_row, True
            continuation = cls._continuation_value_candidates(
                label,
                ordered_same_row,
                candidates,
            )
            return [*ordered_same_row, *continuation], True

        below = [candidate for candidate in candidates if candidate.top >= label.bottom]
        if not below:
            return None
        nearest_top = min(candidate.top for candidate in below)
        nearest_row = [
            candidate
            for candidate in below
            if candidate.top - nearest_top <= height * 0.75
        ]
        if len(nearest_row) != 1:
            return None
        return sorted(nearest_row, key=lambda candidate: (candidate.left, candidate.top)), False

    @staticmethod
    def _continuation_value_candidates(
        label: OcrToken,
        initial_row: list[OcrToken],
        candidates: list[OcrToken],
        *,
        value_column_left: float | None = None,
    ) -> list[OcrToken]:
        height = max(label.bottom - label.top, 1)
        if value_column_left is None:
            value_column_left = min(token.left for token in initial_row)
        initial_ids = {id(token) for token in initial_row}
        remaining = [
            token
            for token in candidates
            if id(token) not in initial_ids
            and token.top >= label.bottom
            and token.left >= value_column_left - height
        ]
        previous_bottom = max((token.bottom for token in initial_row), default=label.bottom)
        continuation: list[OcrToken] = []
        while remaining:
            nearest_top = min(token.top for token in remaining)
            if nearest_top - previous_bottom > height:
                break
            row = [token for token in remaining if token.top - nearest_top <= height * 0.75]
            continuation.extend(sorted(row, key=lambda token: (token.left, token.top)))
            previous_bottom = max(token.bottom for token in row)
            row_ids = {id(token) for token in row}
            remaining = [token for token in remaining if id(token) not in row_ids]
        return continuation

    @staticmethod
    def _inline_value_left(label: OcrToken) -> float:
        separator_index = min(
            (index for index, character in enumerate(label.text) if character in {":", "："}),
            default=len(label.text) - 1,
        )
        prefix_ratio = (separator_index + 1) / max(len(label.text), 1)
        return label.left + (label.right - label.left) * prefix_ratio

    @staticmethod
    def _with_confidence_status(field: ExtractedField, minimum_confidence: float) -> ExtractedField:
        if (
            field.status is FieldExtractionStatus.EXTRACTED
            and field.confidence is not None
            and field.confidence < minimum_confidence
        ):
            return field.model_copy(update={"status": FieldExtractionStatus.LOW_CONFIDENCE})
        return field

    @staticmethod
    def _failure_category(
        document_kind: DetectedDocumentKind,
        document_confidence: float | None,
        fields: BusinessRegistrationFields,
        minimum_confidence: float,
        *,
        has_readable_tokens: bool,
    ) -> FailureCategory | None:
        if not has_readable_tokens:
            return FailureCategory.UNREADABLE
        if document_kind is DetectedDocumentKind.UNDETERMINED:
            return FailureCategory.DOCUMENT_TYPE_UNDETERMINED
        if document_kind is not DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE:
            return FailureCategory.DOCUMENT_TYPE_MISMATCH
        statuses = {field.status for _, field in fields}
        if FieldExtractionStatus.MISSING in statuses:
            return FailureCategory.REQUIRED_FIELD_MISSING
        if FieldExtractionStatus.INVALID_FORMAT in statuses:
            return FailureCategory.INVALID_FIELD_FORMAT
        if document_confidence is None or document_confidence < minimum_confidence:
            return FailureCategory.LOW_CONFIDENCE
        if FieldExtractionStatus.LOW_CONFIDENCE in statuses:
            return FailureCategory.LOW_CONFIDENCE
        return None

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

    @classmethod
    def _normalize_company_name(cls, value: str) -> str | None:
        return cls._normalize_bounded_text(value, max_length=200)

    @classmethod
    def _normalize_business_address(cls, value: str) -> str | None:
        return cls._normalize_bounded_text(value, max_length=500)

    @staticmethod
    def _normalize_bounded_text(value: str, *, max_length: int) -> str | None:
        normalized = " ".join(unicodedata.normalize("NFC", value).strip().split())
        if not 1 <= len(normalized) <= max_length:
            return None
        if any(unicodedata.category(character).startswith("C") for character in normalized):
            return None
        if not any(character.isalnum() for character in normalized):
            return None
        return normalized
