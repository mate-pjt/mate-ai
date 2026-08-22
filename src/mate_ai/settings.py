from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class OcrSettings(BaseSettings):
    """OCR 다운로드와 판독 자원 경계를 환경변수에서 읽는다."""

    model_config = SettingsConfigDict(env_prefix="MATE_OCR_", extra="ignore")

    environment: Literal["local", "test", "production"] = "local"
    provider: Literal["paddle", "codex-cli"] | None = None
    internal_token: SecretStr = Field(min_length=32)
    download_allowed_hosts: frozenset[str] = frozenset({"localhost", "127.0.0.1"})
    allow_http_download: bool = False
    request_timeout_seconds: float = Field(default=25.0, gt=0, le=180)
    download_timeout_seconds: float = Field(default=10.0, gt=0, le=15)
    processing_timeout_seconds: float = Field(default=20.0, gt=0, le=170)
    worker_startup_timeout_seconds: float = Field(default=120.0, gt=0, le=300)
    worker_recovery_delay_seconds: float = Field(default=1.0, gt=0, le=60)
    max_download_bytes: int = Field(default=10 * 1024 * 1024, ge=1, le=10 * 1024 * 1024)
    minimum_confidence: float | None = Field(default=None, ge=0, le=1)
    render_dpi: int = Field(default=200, ge=72, le=300)
    min_image_dimension: int = Field(default=256, ge=1, le=256)
    max_image_dimension: int = Field(default=10_000, ge=256, le=10_000)
    max_image_pixels: int = Field(default=40_000_000, ge=65_536, le=40_000_000)
    quality_analysis_max_dimension: int = Field(default=2_000, ge=256, le=4_000)
    minimum_sharpness_score: float = Field(default=8.0, ge=0, le=10_000)
    codex_cli_executable: str = Field(default="codex", min_length=1, max_length=1_024)
    codex_cli_model: str | None = Field(default=None, min_length=1, max_length=100)
    codex_cli_timeout_seconds: float = Field(default=15.0, gt=0, le=150)

    @model_validator(mode="after")
    def validate_environment_policy(self) -> OcrSettings:
        """local만 0.80 기본값을 허용하고 배포 환경은 명시적 임계값을 요구한다."""
        if self.provider is None:
            self.provider = "codex-cli" if self.environment == "local" else "paddle"
        if not self.download_allowed_hosts or any(not host.strip() for host in self.download_allowed_hosts):
            raise ValueError("download host allowlist가 필요합니다")
        if self.download_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("download timeout은 전체 요청 timeout보다 짧아야 합니다")
        if self.processing_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("processing timeout은 전체 요청 timeout보다 짧아야 합니다")
        if self.provider == "codex-cli":
            if self.environment != "local":
                raise ValueError("Codex CLI OCR provider는 local에서만 사용할 수 있습니다")
            if self.codex_cli_timeout_seconds >= self.processing_timeout_seconds:
                raise ValueError("Codex CLI timeout은 worker 처리 timeout보다 짧아야 합니다")
        self.download_allowed_hosts = frozenset(host.strip().lower() for host in self.download_allowed_hosts)
        if self.minimum_confidence is None:
            if self.environment != "local":
                raise ValueError("test와 production은 OCR confidence를 명시해야 합니다")
            self.minimum_confidence = 0.80
        return self
