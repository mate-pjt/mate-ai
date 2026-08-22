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
    CodexCliProcessRunner,
)
from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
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


def _readable_result() -> dict[str, object]:
    return {
        "document_readable": True,
        "quality_issue": "NONE",
        "rotation_degrees": 0,
        "business_number": "123-45-67891",
        "representative_name": "테스트대표",
        "opening_date": "2020년 1월 1일",
    }


def test_extracts_only_required_fields_through_schema_and_existing_validator(monkeypatch) -> None:
    monkeypatch.setenv("NARA_SERVICE_KEY", "must-not-be-inherited")
    runner = ResultWritingRunner(_readable_result())
    settings = _settings()
    engine = CodexCliBusinessRegistrationOcrEngine(settings, runner)

    engine.load()
    tokens = engine.recognize(Image.new("RGB", (300, 400), "white"))
    fields = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert fields.business_number.value == "1234567891"
    assert fields.representative_name.value == "테스트대표"
    assert fields.opening_date.value == "20200101"
    execution = runner.commands[1]
    assert "--ephemeral" in execution
    assert "--ignore-user-config" in execution
    assert "--ignore-rules" in execution
    assert "--sandbox" in execution
    assert execution[execution.index("--sandbox") + 1] == "read-only"
    assert "NARA_SERVICE_KEY" not in runner.environments[1]


@pytest.mark.parametrize(
    ("issue", "expected"),
    [
        ("BLURRED", FailureCategory.UNREADABLE),
        ("NOT_BUSINESS_REGISTRATION", FailureCategory.UNREADABLE),
        ("MISSING_FIELD", FailureCategory.REQUIRED_FIELD_MISSING),
    ],
)
def test_maps_unreadable_results_without_exposing_model_text(issue: str, expected: FailureCategory) -> None:
    runner = ResultWritingRunner(
        {
            "document_readable": False,
            "quality_issue": issue,
            "rotation_degrees": 0,
            "business_number": "",
            "representative_name": "",
            "opening_date": "",
        }
    )
    engine = CodexCliBusinessRegistrationOcrEngine(_settings(), runner)
    engine.load()

    with pytest.raises(OcrFailure) as captured:
        engine.recognize(Image.new("RGB", (300, 400), "white"))

    assert captured.value.category == expected


def test_maps_cli_deadline_to_processing_timeout() -> None:
    engine = CodexCliBusinessRegistrationOcrEngine(_settings(), TimeoutAfterLoginRunner(_readable_result()))
    engine.load()

    with pytest.raises(OcrFailure) as captured:
        engine.recognize(Image.new("RGB", (300, 400), "white"))

    assert captured.value.category == FailureCategory.PROCESSING_TIMEOUT


@pytest.mark.parametrize(
    "result",
    [
        {**_readable_result(), "rotation_degrees": 45},
        {**_readable_result(), "unexpected_full_text": "must not be accepted"},
    ],
)
def test_rejects_results_outside_the_minimal_schema(result: dict[str, object]) -> None:
    engine = CodexCliBusinessRegistrationOcrEngine(_settings(), ResultWritingRunner(result))
    engine.load()

    with pytest.raises(OcrFailure) as captured:
        engine.recognize(Image.new("RGB", (300, 400), "white"))

    assert captured.value.category == FailureCategory.INTERNAL_ERROR


def test_rejects_readable_result_with_an_empty_required_field() -> None:
    engine = CodexCliBusinessRegistrationOcrEngine(
        _settings(),
        ResultWritingRunner({**_readable_result(), "opening_date": ""}),
    )
    engine.load()

    with pytest.raises(OcrFailure) as captured:
        engine.recognize(Image.new("RGB", (300, 400), "white"))

    assert captured.value.category == FailureCategory.REQUIRED_FIELD_MISSING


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
