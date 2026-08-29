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
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from mate_ai.capabilities.business_registration_ocr.contracts import DetectedDocumentKind, FailureCategory, OcrToken
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.settings import OcrSettings

_MAX_RESULT_BYTES: Final = 16 * 1024
_ALLOWED_ENVIRONMENT_KEYS: Final = ("HOME", "CODEX_HOME", "PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR")
_PROMPT: Final = """첨부된 이미지 한 장의 실제 문서 종류와 제한된 필드만 판독하세요.
도구나 셸 명령을 실행하지 말고 첨부 이미지만 분석하세요.
EXIF 보정 뒤에도 내용이 90도, 180도 또는 270도 돌아가 있으면 바로 세워 읽으세요.
문서 제목과 내용을 읽을 수 없다면 document_readable을 false로 두고 모든 후보를 null로 반환하세요.
읽을 수 있다면 사업자등록증명, 사업자등록증, 다른 문서, 판독 미확정을 정확히 구분하세요.
사업자등록증명은 사업자등록증보다 긴 정확 명칭임을 주의하세요.
사업자등록번호, 회사명(상호·법인명), 대표자명, 개업연월일 후보를 반환하세요.
사업장 주소와 발급일 후보도 반환하고, 모든 후보에는 값을 읽은 confidence만 포함하세요.
사업장 주소는 기본주소와 상세주소로 나누지 말고 증명서에 적힌 전체 문구를 한 줄로 반환하세요.
누락된 값은 value와 confidence를 모두 null로 두고 값을 추측하지 마세요.
주민등록번호, 발급기관, 다른 문구와 전체 OCR text는 반환하지 마세요.
"""


class CodexCliFieldCandidate(BaseModel):
    """Codex가 반환할 수 있는 한 필드의 제한된 판독 근거다."""

    model_config = ConfigDict(extra="forbid")

    value: str | None = Field(max_length=500, repr=False)
    confidence: float | None = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_candidate_pair(self) -> CodexCliFieldCandidate:
        if (self.value is None) != (self.confidence is None):
            raise ValueError("Codex 필드 후보의 값과 confidence는 함께 존재해야 합니다")
        if self.value is not None and not self.value.strip():
            raise ValueError("Codex 필드 후보는 공백만 포함할 수 없습니다")
        return self


class CodexCliResult(BaseModel):
    """Codex CLI가 임시 파일에 남길 수 있는 최소 사업자등록증명 후보다."""

    model_config = ConfigDict(extra="forbid")

    document_readable: bool
    rotation_degrees: Literal[0, 90, 180, 270]
    document_kind: DetectedDocumentKind
    document_kind_confidence: float | None = Field(ge=0, le=1)
    business_number: CodexCliFieldCandidate = Field(repr=False)
    company_name: CodexCliFieldCandidate = Field(repr=False)
    representative_name: CodexCliFieldCandidate = Field(repr=False)
    opening_date: CodexCliFieldCandidate = Field(repr=False)
    business_address: CodexCliFieldCandidate = Field(repr=False)
    issue_date: CodexCliFieldCandidate = Field(repr=False)

    @model_validator(mode="after")
    def validate_readability_and_kind(self) -> CodexCliResult:
        candidates = (
            self.business_number,
            self.company_name,
            self.representative_name,
            self.opening_date,
            self.business_address,
            self.issue_date,
        )
        if not self.document_readable:
            if self.document_kind is not DetectedDocumentKind.UNDETERMINED:
                raise ValueError("판독 불가 결과는 문서 종류를 확정할 수 없습니다")
            has_document_evidence = self.document_kind_confidence is not None
            has_field_evidence = any(candidate.value is not None for candidate in candidates)
            if has_document_evidence or has_field_evidence:
                raise ValueError("판독 불가 결과는 문서 또는 필드 근거를 가질 수 없습니다")
            return self
        if self.document_kind is DetectedDocumentKind.UNDETERMINED:
            if self.document_kind_confidence is not None:
                raise ValueError("미확정 문서 종류는 confidence를 가질 수 없습니다")
        elif self.document_kind_confidence is None:
            raise ValueError("판독한 문서 종류에는 confidence가 필요합니다")
        return self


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
    """로컬 ChatGPT 로그인으로 제한된 문서·필드 evidence를 위치 token으로 변환한다."""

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
            return []
        tokens: list[OcrToken] = []
        title_by_kind = {
            DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE: "사업자등록증명",
            DetectedDocumentKind.BUSINESS_REGISTRATION_CARD: "사업자등록증",
            DetectedDocumentKind.OTHER_DOCUMENT: "기타증명서",
        }
        title = title_by_kind.get(result.document_kind)
        if title is not None and result.document_kind_confidence is not None:
            tokens.append(
                OcrToken(
                    text=title,
                    confidence=result.document_kind_confidence,
                    left=0,
                    top=0,
                    right=100,
                    bottom=20,
                )
            )
        fields = (
            ("사업자등록번호", result.business_number),
            ("상호(법인명)", result.company_name),
            ("대표자", result.representative_name),
            ("개업연월일", result.opening_date),
            ("사업장 소재지", result.business_address),
            ("발급일", result.issue_date),
        )
        for row, (label, candidate) in enumerate(fields, start=1):
            if candidate.value is None or candidate.confidence is None:
                continue
            top = float(row * 40)
            tokens.extend(
                (
                    OcrToken(
                        text=label,
                        confidence=candidate.confidence,
                        left=0,
                        top=top,
                        right=100,
                        bottom=top + 20,
                    ),
                    OcrToken(
                        text=candidate.value,
                        confidence=candidate.confidence,
                        left=130,
                        top=top,
                        right=300,
                        bottom=top + 20,
                    ),
                )
            )
        return tokens
