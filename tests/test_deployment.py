from __future__ import annotations

import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from pydantic import ValidationError

from mate_ai.capabilities.business_registration_ocr.adapters.downloader import SecureDocumentDownloader
from mate_ai.capabilities.business_registration_ocr.adapters.providers.paddle import PaddleOcrEngine
from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.settings import OcrSettings

ROOT = Path(__file__).resolve().parents[1]


def test_common_dependencies_do_not_install_either_paddle_distribution() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    dependencies = project["dependencies"] + project["optional-dependencies"]["paddle"]

    assert not any(requirement.startswith(("paddlepaddle=", "paddlepaddle-gpu=")) for requirement in dependencies)
    assert "paddleocr==3.7.0" in dependencies
    assert "paddlex[ocr-core]==3.7.0" in dependencies


def test_model_builder_uses_cpu_with_the_same_ocr_options_as_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    build_factory = Mock()
    monkeypatch.setitem(sys.modules, "paddleocr", SimpleNamespace(PaddleOCR=build_factory))

    # 모델 다운로드를 수행할 실제 공급자는 호출하지 않고 build 진입점의 전달값만 확인한다.
    runpy.run_path(str(ROOT / "scripts/download_paddle_models.py"), run_name="__main__")

    build_factory.assert_called_once()
    build_options = dict(build_factory.call_args.kwargs)
    assert build_options.pop("device") == "cpu"
    build_factory.return_value.predict.assert_not_called()

    runtime_factory = Mock()
    engine = PaddleOcrEngine(runtime_factory)
    monkeypatch.setattr(engine, "_load_gpu_runtime", Mock())
    monkeypatch.setattr(engine, "_warm_up", Mock())
    engine.load()
    runtime_options = dict(runtime_factory.call_args.kwargs)

    assert runtime_options.pop("device") == "gpu:0"
    assert runtime_options == build_options


@pytest.fixture(scope="module")
def docker_cli() -> str:
    executable = shutil.which("docker")
    if executable is None:
        pytest.skip("Docker Compose CLI is required for deployment config checks")
    return executable


def deployment_environment() -> dict[str, str]:
    # 실제 token, Compose override, .env 값을 가져오지 않는다. daemon 연결도 필요하지 않다.
    return {
        **{name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ},
        "MATE_OCR_IMAGE": "mate-ai:synthetic-gpu-config-test",
        "MATE_OCR_INTERNAL_TOKEN": "t" * 32,
        "MATE_OCR_DOWNLOAD_ALLOWED_HOSTS": '["example-bucket.s3.ap-northeast-2.amazonaws.com"]',
        "MATE_OCR_MINIMUM_CONFIDENCE": "0.80",
    }


def compose_config(docker_cli: str, environment: dict[str, str], *, local: bool = False) -> subprocess.CompletedProcess:
    filename = "docker-compose.yml" if local else "docker-compose.gpu.yml"
    return subprocess.run(  # noqa: S603
        [docker_cli, "compose", "--env-file", os.devnull, "-f", str(ROOT / filename),
         "--profile", "paddle", "config", "--format", "json"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


@pytest.fixture(scope="module")
def gpu_service(docker_cli: str) -> dict:
    result = compose_config(docker_cli, deployment_environment())
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["services"]["ai"]


@pytest.mark.parametrize(
    "missing",
    ["MATE_OCR_IMAGE", "MATE_OCR_INTERNAL_TOKEN", "MATE_OCR_DOWNLOAD_ALLOWED_HOSTS", "MATE_OCR_MINIMUM_CONFIDENCE"],
)
@pytest.mark.parametrize("empty", [False, True])
def test_deployment_rejects_absent_or_empty_required_settings(docker_cli: str, missing: str, empty: bool) -> None:
    environment = deployment_environment()
    if empty:
        environment[missing] = ""
    else:
        environment.pop(missing)

    result = compose_config(docker_cli, environment)

    assert result.returncode != 0
    assert missing in result.stderr


def assert_one_gpu(service: dict) -> None:
    assert service["deploy"]["resources"]["reservations"]["devices"] == [
        {"driver": "nvidia", "count": 1, "capabilities": ["gpu"]}
    ]


def test_gpu_deployment_is_internal_and_preserves_container_restrictions(gpu_service: dict) -> None:
    assert_one_gpu(gpu_service)
    assert gpu_service["platform"] == "linux/amd64"
    assert "build" not in gpu_service
    assert "extra_hosts" not in gpu_service
    assert "network_mode" not in gpu_service
    assert len(gpu_service["ports"]) == 1
    port = gpu_service["ports"][0]
    assert (port["host_ip"], port["published"], port["target"]) == ("127.0.0.1", "8100", 8000)
    assert gpu_service["read_only"] is True
    assert gpu_service["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in gpu_service["security_opt"]
    # 실제 호스트 임시 파일 생성이 아니라 컨테이너 설정 문자열의 검증이다.
    assert gpu_service["tmpfs"] == ["/tmp:rw,noexec,nosuid,size=256m"]  # noqa: S108
    assert int(gpu_service["mem_limit"]) == 6 * 1024**3
    assert gpu_service["environment"]["MATE_OCR_PROVIDER"] == "paddle"
    assert gpu_service["environment"]["MATE_OCR_ENVIRONMENT"] == "test"
    assert gpu_service["environment"]["MATE_OCR_ALLOW_HTTP_DOWNLOAD"] == "false"


def test_explicit_local_paddle_profile_also_requires_gpu(docker_cli: str) -> None:
    result = compose_config(docker_cli, deployment_environment(), local=True)
    assert result.returncode == 0, result.stderr
    service = json.loads(result.stdout)["services"]["ai"]

    assert_one_gpu(service)
    assert service["profiles"] == ["paddle"]


def deployed_settings(gpu_service: dict, **overrides: object) -> OcrSettings:
    environment = gpu_service["environment"]
    values = {
        "environment": environment["MATE_OCR_ENVIRONMENT"],
        "provider": environment["MATE_OCR_PROVIDER"],
        "internal_token": environment["MATE_OCR_INTERNAL_TOKEN"],
        "download_allowed_hosts": json.loads(environment["MATE_OCR_DOWNLOAD_ALLOWED_HOSTS"]),
        "minimum_confidence": environment["MATE_OCR_MINIMUM_CONFIDENCE"],
        "allow_http_download": environment["MATE_OCR_ALLOW_HTTP_DOWNLOAD"],
    }
    return OcrSettings(**(values | overrides))


def test_application_rejects_weak_token_or_empty_allowlist_in_deployment(gpu_service: dict) -> None:
    weak_token = "t" * 3
    with pytest.raises(ValidationError):
        deployed_settings(gpu_service, internal_token=weak_token)
    with pytest.raises(ValidationError):
        deployed_settings(gpu_service, download_allowed_hosts=[])


async def test_deployment_settings_allow_only_approved_https_host(gpu_service: dict) -> None:
    settings = deployed_settings(gpu_service)
    requests: list[httpx.Request] = []
    body = b"synthetic"

    def response(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
        downloader = SecureDocumentDownloader(settings, client)
        for url in (
            "http://example-bucket.s3.ap-northeast-2.amazonaws.com/object",
            "https://other-bucket.s3.ap-northeast-2.amazonaws.com/object",
            "https://host.docker.internal/object",
        ):
            with pytest.raises(OcrFailure) as captured:
                await downloader.download(url, "0" * 64)
            assert captured.value.category is FailureCategory.UNSUPPORTED_ACTUAL_TYPE
        assert requests == []

        result = await downloader.download(
            "https://example-bucket.s3.ap-northeast-2.amazonaws.com/object",
            hashlib.sha256(body).hexdigest(),
        )

    assert result == body
    assert len(requests) == 1
