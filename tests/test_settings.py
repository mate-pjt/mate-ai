from __future__ import annotations

import pytest
from pydantic import ValidationError

from mate_ai.settings import OcrSettings


def test_local_uses_explicitly_documented_default_confidence() -> None:
    settings = OcrSettings(internal_token="t" * 32)

    assert settings.minimum_confidence == 0.8
    assert settings.provider == "codex-cli"


@pytest.mark.parametrize("environment", ["test", "production"])
def test_deployed_environments_require_explicit_confidence(environment: str) -> None:
    with pytest.raises(ValidationError):
        OcrSettings(environment=environment, internal_token="t" * 32)

    settings = OcrSettings(environment=environment, internal_token="t" * 32, minimum_confidence=0.8)
    assert settings.provider == "paddle"


def test_secret_is_redacted_from_settings_repr() -> None:
    token = "secret-token-that-must-not-appear-123"
    settings = OcrSettings(internal_token=token)

    assert token not in repr(settings)


def test_stage_timeouts_must_finish_before_spring_read_timeout() -> None:
    settings = OcrSettings(internal_token="t" * 32)

    assert settings.download_timeout_seconds < settings.request_timeout_seconds < 30
    assert settings.processing_timeout_seconds < settings.request_timeout_seconds

    with pytest.raises(ValidationError):
        OcrSettings(
            internal_token="t" * 32,
            request_timeout_seconds=10,
            download_timeout_seconds=10,
        )


def test_codex_cli_provider_is_local_only_and_has_an_inner_deadline() -> None:
    with pytest.raises(ValidationError):
        OcrSettings(
            environment="test",
            provider="codex-cli",
            internal_token="t" * 32,
            minimum_confidence=0.8,
        )

    with pytest.raises(ValidationError):
        OcrSettings(
            provider="codex-cli",
            internal_token="t" * 32,
            processing_timeout_seconds=10,
            codex_cli_timeout_seconds=10,
        )
