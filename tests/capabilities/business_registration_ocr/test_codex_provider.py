from __future__ import annotations

import json
import signal
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from PIL import Image

import mate_ai.capabilities.business_registration_ocr.adapters.providers.codex_cli as codex_cli_module
from mate_ai.capabilities.business_registration_ocr.adapters.providers.codex_cli import (
    CliProcessRunner,
    CliProcessTimeout,
    CodexCliBusinessRegistrationOcrEngine,
    CodexCliFieldCandidate,
    CodexCliProcessRunner,
    CodexCliResult,
)
from mate_ai.capabilities.business_registration_ocr.contracts import (
    DetectedDocumentKind,
    ExecutionStatus,
    FailureCategory,
    FieldExtractionStatus,
)
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.processing.extractor import BusinessRegistrationExtractor
from mate_ai.settings import OcrSettings


class ResultWritingRunner(CliProcessRunner):
    def __init__(self, result: dict[str, object]) -> None:
        self.result = result
        self.commands: list[tuple[str, ...]] = []
        self.environments: list[Mapping[str, str]] = []

    def run(
        self,
        command: Sequence[str],
        *,
        working_directory: Path,
        environment: Mapping[str, str],
        timeout_seconds: float,
    ) -> None:
        del working_directory, timeout_seconds
        normalized = tuple(command)
        self.commands.append(normalized)
        self.environments.append(environment)
        if "exec" not in normalized:
            return
        result_path = Path(normalized[normalized.index("-o") + 1])
        result_path.write_text(json.dumps(self.result, ensure_ascii=False), encoding="utf-8")


class TimeoutAfterLoginRunner(ResultWritingRunner):
    def run(
        self,
        command: Sequence[str],
        *,
        working_directory: Path,
        environment: Mapping[str, str],
        timeout_seconds: float,
    ) -> None:
        if "exec" in command:
            raise CliProcessTimeout
        super().run(
            command,
            working_directory=working_directory,
            environment=environment,
            timeout_seconds=timeout_seconds,
        )


class TimeoutProcess:
    pid = 43_210

    def __init__(self) -> None:
        self.wait_count = 0
        self.killed = False

    def wait(self, timeout: float) -> int:
        self.wait_count += 1
        if self.wait_count == 1:
            raise subprocess.TimeoutExpired("codex", timeout)
        return -signal.SIGKILL

    def poll(self) -> int | None:
        return None

    def kill(self) -> None:
        self.killed = True


def _settings() -> OcrSettings:
    return OcrSettings(
        provider="codex-cli",
        internal_token="t" * 32,
        codex_cli_executable="/usr/bin/true",
    )


def _candidate(value: str | None, confidence: float | None = 0.95) -> dict[str, object]:
    return {"value": value, "confidence": confidence if value is not None else None}


def _readable_result(
    *,
    kind: DetectedDocumentKind = DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE,
    kind_confidence: float | None = 0.95,
) -> dict[str, object]:
    return {
        "document_readable": True,
        "rotation_degrees": 0,
        "document_kind": kind.value,
        "document_kind_confidence": kind_confidence,
        "business_number": _candidate("100-00-00009"),
        "company_name": _candidate("주식회사 테스트"),
        "representative_name": _candidate("테스트대표"),
        "opening_date": _candidate("2020년 1월 1일"),
        "business_address": _candidate("서울특별시 중구 세종대로 1"),
        "issue_date": _candidate("2026년 8월 20일"),
    }


def _recognize_and_analyze(result: dict[str, object]):
    engine = CodexCliBusinessRegistrationOcrEngine(_settings(), ResultWritingRunner(result))
    engine.load()
    tokens = engine.recognize(Image.new("RGB", (300, 400), "white"))
    return BusinessRegistrationExtractor().extract(tokens, 0.8)


def test_translates_minimal_candidates_to_common_analysis_without_leaking_environment(monkeypatch) -> None:
    monkeypatch.setenv("NARA_SERVICE_KEY", "must-not-be-inherited")
    runner = ResultWritingRunner(_readable_result())
    engine = CodexCliBusinessRegistrationOcrEngine(_settings(), runner)

    engine.load()
    tokens = engine.recognize(Image.new("RGB", (300, 400), "white"))
    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.status is ExecutionStatus.SUCCEEDED
    assert result.detected_document_kind is DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE
    assert result.fields.business_number.value == "1000000009"
    assert result.fields.company_name.value == "주식회사 테스트"
    assert result.fields.representative_name.value == "테스트대표"
    assert result.fields.opening_date.value == "20200101"
    assert result.fields.business_address.value == "서울특별시 중구 세종대로 1"
    assert result.fields.issue_date.value == "20260820"
    execution = runner.commands[1]
    assert "--ephemeral" in execution
    assert "--ignore-user-config" in execution
    assert "--ignore-rules" in execution
    assert "--sandbox" in execution
    assert execution[execution.index("--sandbox") + 1] == "read-only"
    assert "NARA_SERVICE_KEY" not in runner.environments[1]


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (DetectedDocumentKind.BUSINESS_REGISTRATION_CARD, FailureCategory.DOCUMENT_TYPE_MISMATCH),
        (DetectedDocumentKind.OTHER_DOCUMENT, FailureCategory.DOCUMENT_TYPE_MISMATCH),
    ],
)
def test_provider_kind_evidence_does_not_copy_success(kind: DetectedDocumentKind, expected: FailureCategory) -> None:
    result = _recognize_and_analyze(_readable_result(kind=kind))

    assert result.status is ExecutionStatus.FAILED
    assert result.detected_document_kind is kind
    assert result.failure_category is expected


def test_high_self_reported_confidence_cannot_bypass_common_field_validation() -> None:
    raw = _readable_result()
    raw["business_number"] = _candidate("100-00-00008", 1.0)

    result = _recognize_and_analyze(raw)

    assert result.status is ExecutionStatus.FAILED
    assert result.failure_category is FailureCategory.INVALID_FIELD_FORMAT
    assert result.fields.business_number.status is FieldExtractionStatus.INVALID_FORMAT


def test_candidate_confidence_is_preserved_as_bounded_evidence_and_low_score_fails() -> None:
    raw = _readable_result()
    raw["issue_date"] = _candidate("2026년 8월 20일", 0.79)

    result = _recognize_and_analyze(raw)

    assert result.failure_category is FailureCategory.LOW_CONFIDENCE
    assert result.fields.issue_date.value == "20260820"
    assert result.fields.issue_date.confidence == 0.79
    assert result.fields.issue_date.status is FieldExtractionStatus.LOW_CONFIDENCE


@pytest.mark.parametrize("field_name", ["company_name", "business_address", "issue_date"])
def test_missing_candidate_becomes_common_missing_state_without_provider_failure(field_name: str) -> None:
    raw = _readable_result()
    raw[field_name] = _candidate(None, None)

    result = _recognize_and_analyze(raw)

    assert result.failure_category is FailureCategory.REQUIRED_FIELD_MISSING
    assert getattr(result.fields, field_name).status is FieldExtractionStatus.MISSING


def test_undetermined_kind_does_not_synthesize_a_canonical_title() -> None:
    raw = _readable_result(kind=DetectedDocumentKind.UNDETERMINED, kind_confidence=None)

    result = _recognize_and_analyze(raw)

    assert result.detected_document_kind is DetectedDocumentKind.UNDETERMINED
    assert result.failure_category is FailureCategory.DOCUMENT_TYPE_UNDETERMINED


def test_unreadable_result_without_candidates_becomes_common_unreadable() -> None:
    raw = {
        "document_readable": False,
        "rotation_degrees": 0,
        "document_kind": DetectedDocumentKind.UNDETERMINED.value,
        "document_kind_confidence": None,
        "business_number": _candidate(None, None),
        "company_name": _candidate(None, None),
        "representative_name": _candidate(None, None),
        "opening_date": _candidate(None, None),
        "business_address": _candidate(None, None),
        "issue_date": _candidate(None, None),
    }

    result = _recognize_and_analyze(raw)

    assert result.failure_category is FailureCategory.UNREADABLE


def test_candidate_and_result_repr_do_not_expose_extracted_values() -> None:
    sensitive_value = "민감회사주소값"
    candidate = CodexCliFieldCandidate(value=sensitive_value, confidence=0.95)
    raw = _readable_result()
    raw["business_address"] = _candidate(sensitive_value)
    result = CodexCliResult.model_validate(raw)

    assert sensitive_value not in repr(candidate)
    assert sensitive_value not in repr(result)
    assert "business_address" not in repr(result)


def test_codex_output_schema_requires_nullable_fields_instead_of_allowing_omission() -> None:
    schema = CodexCliResult.model_json_schema()

    assert set(schema["required"]) == set(schema["properties"])
    candidate_schema = schema["$defs"]["CodexCliFieldCandidate"]
    assert set(candidate_schema["required"]) == set(candidate_schema["properties"])


@pytest.mark.parametrize(
    "result",
    [
        {**_readable_result(), "rotation_degrees": 45},
        {**_readable_result(), "unexpected_full_text": "must not be accepted"},
        {**_readable_result(), "issue_date": {"value": "20260820", "confidence": None}},
        {**_readable_result(), "document_kind_confidence": None},
        {
            **_readable_result(kind=DetectedDocumentKind.UNDETERMINED, kind_confidence=None),
            "document_readable": False,
            "business_number": _candidate("100-00-00009"),
        },
    ],
)
def test_rejects_schema_and_readability_contradictions(result: dict[str, object]) -> None:
    engine = CodexCliBusinessRegistrationOcrEngine(_settings(), ResultWritingRunner(result))
    engine.load()

    with pytest.raises(OcrFailure) as captured:
        engine.recognize(Image.new("RGB", (300, 400), "white"))

    assert captured.value.category == FailureCategory.INTERNAL_ERROR


def test_maps_cli_deadline_to_processing_timeout() -> None:
    engine = CodexCliBusinessRegistrationOcrEngine(_settings(), TimeoutAfterLoginRunner(_readable_result()))
    engine.load()

    with pytest.raises(OcrFailure) as captured:
        engine.recognize(Image.new("RGB", (300, 400), "white"))

    assert captured.value.category == FailureCategory.PROCESSING_TIMEOUT


def test_process_deadline_kills_the_entire_codex_process_group(monkeypatch, tmp_path: Path) -> None:
    process = TimeoutProcess()
    killed: list[tuple[int, signal.Signals]] = []
    monkeypatch.setattr(codex_cli_module.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(codex_cli_module.os, "killpg", lambda pid, sig: killed.append((pid, sig)))

    with pytest.raises(CliProcessTimeout):
        CodexCliProcessRunner().run(
            ("/usr/bin/true",),
            working_directory=tmp_path,
            environment={},
            timeout_seconds=0.01,
        )

    assert killed == [(process.pid, signal.SIGKILL)]
    assert process.wait_count == 2
    assert not process.killed
