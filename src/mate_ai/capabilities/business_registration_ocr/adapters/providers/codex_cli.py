from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final, Literal, Protocol

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory, OcrToken
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.settings import OcrSettings

_MAX_RESULT_BYTES: Final = 16 * 1024
_ALLOWED_ENVIRONMENT_KEYS: Final = ("HOME", "CODEX_HOME", "PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR")
_PROMPT: Final = """첨부된 이미지 한 장은 사업자등록증 후보입니다.
도구나 셸 명령을 실행하지 말고 첨부 이미지만 분석하세요.
EXIF 보정 뒤에도 내용이 90도, 180도 또는 270도 돌아가 있으면 바로 세워 읽으세요.
이미지가 심하게 흐리거나 손상됐거나 사업자등록증이 아니거나 필수값을 확실히 읽을 수 없으면
document_readable을 false로 두고 값을 추측하지 마세요.
읽을 수 있으면 사업자등록번호, 대표자명, 개업연월일만 이미지에 적힌 그대로 반환하세요.
주민등록번호나 다른 문구와 전체 OCR text는 반환하지 마세요.
"""


class CodexCliResult(BaseModel):
    """Codex CLI가 임시 파일에 남길 수 있는 최소 사업자등록증 결과다."""

    model_config = ConfigDict(extra="forbid")

    document_readable: bool
    quality_issue: Literal["NONE", "BLURRED", "DAMAGED", "NOT_BUSINESS_REGISTRATION", "MISSING_FIELD", "OTHER"]
    rotation_degrees: Literal[0, 90, 180, 270]
    business_number: str = Field(max_length=50)
    representative_name: str = Field(max_length=100)
    opening_date: str = Field(max_length=50)


class CliProcessTimeout(Exception):
    pass


class CliProcessFailure(Exception):
    pass


class CliProcessRunner(Protocol):
    """Codex process 실행과 종료 책임을 OCR 결과 해석에서 분리한다."""

    def run(
        self,
        command: Sequence[str],
        *,
        working_directory: Path,
        environment: Mapping[str, str],
        timeout_seconds: float,
    ) -> None: ...


class CodexCliProcessRunner:
    """CLI 출력과 표준 오류를 폐기하고 deadline에는 전체 child process group을 종료한다."""

    def run(
        self,
        command: Sequence[str],
        *,
        working_directory: Path,
        environment: Mapping[str, str],
        timeout_seconds: float,
    ) -> None:
        process = subprocess.Popen(  # noqa: S603
            list(command),
            cwd=working_directory,
            env=dict(environment),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        previous_sigterm = self._install_sigterm_cleanup(process)
        try:
            return_code = process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            self._terminate_process_group(process)
            raise CliProcessTimeout from None
        finally:
            if previous_sigterm is not None:
                signal.signal(signal.SIGTERM, previous_sigterm)
        if return_code != 0:
            raise CliProcessFailure

    def _install_sigterm_cleanup(self, process: subprocess.Popen[bytes]) -> signal.Handlers | None:
        if threading.current_thread() is not threading.main_thread():
            return None
        previous = signal.getsignal(signal.SIGTERM)

        def terminate_child_group(signum: int, _: object) -> None:
            self._terminate_process_group(process)
            raise SystemExit(128 + signum)

        signal.signal(signal.SIGTERM, terminate_child_group)
        return previous

    @staticmethod
    def _terminate_process_group(process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        finally:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


class CodexCliBusinessRegistrationOcrEngine:
    """로컬 ChatGPT 로그인으로 핵심 세 필드만 구조화해 기존 token extractor에 전달한다."""

    name = "codex-cli"
    engine_version = "external-cli"

    def __init__(
        self,
        settings: OcrSettings,
        process_runner: CliProcessRunner | None = None,
    ) -> None:
        self._configured_executable = settings.codex_cli_executable
        self._model = settings.codex_cli_model
        self._timeout_seconds = settings.codex_cli_timeout_seconds
        self._process_runner = process_runner or CodexCliProcessRunner()
        self._resolved_executable: str | None = None

    @property
    def model_version(self) -> str:
        return self._model or "chatgpt-account-default"

    def load(self) -> None:
        executable = self._resolve_executable()
        with tempfile.TemporaryDirectory(prefix="mate-ai-codex-login-") as temporary_directory:
            working_directory = Path(temporary_directory)
            try:
                self._process_runner.run(
                    (executable, "login", "status"),
                    working_directory=working_directory,
                    environment=self._sanitized_environment(working_directory),
                    timeout_seconds=min(self._timeout_seconds, 5.0),
                )
            except (CliProcessFailure, CliProcessTimeout):
                raise RuntimeError("Codex CLI login is unavailable") from None
        self._resolved_executable = executable

    def recognize(self, image: Image.Image) -> list[OcrToken]:
        if self._resolved_executable is None:
            raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE)
        with tempfile.TemporaryDirectory(prefix="mate-ai-codex-") as temporary_directory:
            working_directory = Path(temporary_directory)
            image_path = working_directory / "document.png"
            schema_path = working_directory / "result.schema.json"
            result_path = working_directory / "result.json"
            image.save(image_path, format="PNG", optimize=False)
            schema_path.write_text(json.dumps(CodexCliResult.model_json_schema()), encoding="utf-8")
            result_path.touch(mode=0o600)
            image_path.chmod(0o600)
            schema_path.chmod(0o600)
            try:
                self._process_runner.run(
                    self._command(image_path, schema_path, result_path),
                    working_directory=working_directory,
                    environment=self._sanitized_environment(working_directory),
                    timeout_seconds=self._timeout_seconds,
                )
            except CliProcessTimeout:
                raise OcrFailure(FailureCategory.PROCESSING_TIMEOUT) from None
            except CliProcessFailure:
                raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE) from None
            result = self._read_result(result_path)
        return self._to_tokens(result)

    def _resolve_executable(self) -> str:
        configured = Path(self._configured_executable).expanduser()
        if configured.is_absolute():
            if configured.is_file() and os.access(configured, os.X_OK):
                return str(configured)
            raise RuntimeError("Codex CLI executable is unavailable")
        resolved = shutil.which(self._configured_executable)
        if resolved is None:
            raise RuntimeError("Codex CLI executable is unavailable")
        return resolved

    def _command(self, image_path: Path, schema_path: Path, result_path: Path) -> tuple[str, ...]:
        command = [
            str(self._resolved_executable),
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--color",
            "never",
            "--image",
            str(image_path),
            "--output-schema",
            str(schema_path),
            "-o",
            str(result_path),
        ]
        if self._model is not None:
            command.extend(("--model", self._model))
        command.append(_PROMPT)
        return tuple(command)

    @staticmethod
    def _sanitized_environment(working_directory: Path) -> dict[str, str]:
        environment = {key: os.environ[key] for key in _ALLOWED_ENVIRONMENT_KEYS if key in os.environ}
        environment["TMPDIR"] = str(working_directory)
        return environment

    @staticmethod
    def _read_result(result_path: Path) -> CodexCliResult:
        try:
            if not result_path.is_file() or result_path.stat().st_size > _MAX_RESULT_BYTES:
                raise ValueError("Codex result is missing or oversized")
            return CodexCliResult.model_validate_json(result_path.read_bytes())
        except (OSError, ValueError, ValidationError):
            raise OcrFailure(FailureCategory.INTERNAL_ERROR) from None

    @staticmethod
    def _to_tokens(result: CodexCliResult) -> list[OcrToken]:
        if not result.document_readable:
            if result.quality_issue == "MISSING_FIELD":
                raise OcrFailure(FailureCategory.REQUIRED_FIELD_MISSING)
            raise OcrFailure(FailureCategory.UNREADABLE)
        values = (result.business_number, result.representative_name, result.opening_date)
        if any(not value.strip() for value in values):
            raise OcrFailure(FailureCategory.REQUIRED_FIELD_MISSING)
        labels = ("사업자등록번호", "대표자", "개업연월일")
        tokens: list[OcrToken] = []
        for row, (label, value) in enumerate(zip(labels, values, strict=True)):
            top = float(row * 40)
            tokens.extend(
                (
                    OcrToken(text=label, confidence=1.0, left=0, top=top, right=100, bottom=top + 20),
                    OcrToken(text=value, confidence=1.0, left=130, top=top, right=300, bottom=top + 20),
                )
            )
        return tokens
