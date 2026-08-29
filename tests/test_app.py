from __future__ import annotations

import hashlib
import multiprocessing
import time
from typing import Any
from uuid import UUID

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from mate_ai.app import create_app
from mate_ai.capabilities.business_registration_ocr.contracts import OcrToken


class FakeEngine:
    name = "paddleocr"
    engine_version = "synthetic-engine"
    model_version = "synthetic-model"

    def load(self) -> None:
        return None

    def recognize(self, image: Image.Image) -> list[OcrToken]:
        assert image.size == (300, 300)
        return [
            OcrToken(text="사업자등록증명", confidence=0.95, left=0, top=0, right=100, bottom=20),
            OcrToken(text="사업자등록번호", confidence=0.95, left=0, top=40, right=100, bottom=60),
            OcrToken(text="100-00-00009", confidence=0.95, left=130, top=40, right=230, bottom=60),
            OcrToken(text="대표자", confidence=0.95, left=0, top=80, right=100, bottom=100),
            OcrToken(text="테스트", confidence=0.95, left=130, top=80, right=230, bottom=100),
            OcrToken(text="개업연월일", confidence=0.95, left=0, top=120, right=100, bottom=140),
            OcrToken(text="2026-08-12", confidence=0.95, left=130, top=120, right=230, bottom=140),
            OcrToken(text="발급일", confidence=0.95, left=0, top=160, right=100, bottom=180),
            OcrToken(text="2026-08-20", confidence=0.95, left=130, top=160, right=230, bottom=180),
            OcrToken(text="상호(법인명)", confidence=0.95, left=0, top=200, right=100, bottom=220),
            OcrToken(text="주식회사 테스트", confidence=0.95, left=130, top=200, right=290, bottom=220),
            OcrToken(text="사업장 소재지", confidence=0.95, left=0, top=240, right=100, bottom=260),
            OcrToken(
                text="서울특별시 중구 세종대로 1",
                confidence=0.95,
                left=130,
                top=240,
                right=390,
                bottom=260,
            ),
        ]


class CardEngine(FakeEngine):
    def recognize(self, image: Image.Image) -> list[OcrToken]:
        tokens = super().recognize(image)
        tokens[0] = OcrToken(text="사업자등록증", confidence=0.95, left=0, top=0, right=100, bottom=20)
        return tokens


class BrokenEngine(FakeEngine):
    def load(self) -> None:
        raise RuntimeError("synthetic load failure")


class HangOnceRecoveringEngine(FakeEngine):
    def __init__(
        self,
        load_count: Any,
        recognition_count: Any,
        replacement_load_started: Any,
        allow_replacement_load: Any,
    ) -> None:
        self._load_count = load_count
        self._recognition_count = recognition_count
        self._replacement_load_started = replacement_load_started
        self._allow_replacement_load = allow_replacement_load

    def load(self) -> None:
        with self._load_count.get_lock():
            self._load_count.value += 1
            load_number = self._load_count.value
        if load_number > 1:
            self._replacement_load_started.set()
            self._allow_replacement_load.wait(timeout=2)

    def recognize(self, image: Image.Image) -> list[OcrToken]:
        with self._recognition_count.get_lock():
            self._recognition_count.value += 1
            recognition_number = self._recognition_count.value
        if recognition_number == 1:
            while True:
                time.sleep(60)
        return super().recognize(image)


def request_body(png_bytes: bytes) -> dict[str, object]:
    return {
        "ocrJobId": "10000000-0000-0000-0000-000000000075",
        "documentId": "20000000-0000-0000-0000-000000000075",
        "versionId": "30000000-0000-0000-0000-000000000075",
        "attempt": 1,
        "documentType": "BUSINESS_REGISTRATION_CERTIFICATE",
        "downloadUrl": "http://storage.local/signed-object?signature=secret",
        "sha256": hashlib.sha256(png_bytes).hexdigest(),
        "contentType": "image/png",
    }


def test_internal_auth_success_contract_and_readiness(settings, png_bytes: bytes) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=png_bytes))
    client = httpx.AsyncClient(transport=transport)
    app = create_app(settings, FakeEngine(), client)
    body = request_body(png_bytes)

    with TestClient(app) as test_client:
        assert test_client.get("/internal/health/ready").status_code == 200
        response = test_client.post(
            f"/internal/v1/ocr-jobs/{body['ocrJobId']}/executions",
            headers={"X-Mate-Internal-Token": settings.internal_token.get_secret_value()},
            json=body,
        )
        payload = response.json()
        assert payload.pop("durationMs") >= 0
        result_digest = payload.pop("resultDigest")
        assert len(result_digest) == 64
        assert payload == {
            "ocrJobId": body["ocrJobId"],
            "documentId": body["documentId"],
            "versionId": body["versionId"],
            "sha256": body["sha256"],
            "status": "SUCCEEDED",
            "detectedContentType": "image/png",
            "pageCount": 1,
            "engine": "paddleocr",
            "engineVersion": "synthetic-engine",
            "modelVersion": "synthetic-model",
            "detectedDocumentKind": "BUSINESS_REGISTRATION_CERTIFICATE",
            "documentKindConfidence": 0.95,
            "fields": {
                "businessNumber": {"value": "1000000009", "confidence": 0.95, "status": "EXTRACTED"},
                "companyName": {"value": "주식회사 테스트", "confidence": 0.95, "status": "EXTRACTED"},
                "representativeName": {"value": "테스트", "confidence": 0.95, "status": "EXTRACTED"},
                "openingDate": {"value": "20260812", "confidence": 0.95, "status": "EXTRACTED"},
                "businessAddress": {
                    "value": "서울특별시 중구 세종대로 1",
                    "confidence": 0.95,
                    "status": "EXTRACTED",
                },
                "issueDate": {"value": "20260820", "confidence": 0.95, "status": "EXTRACTED"},
            },
            "failureCategory": None,
            "retryable": False,
        }


def test_content_failure_http_preserves_detected_kind_fields_and_digest(settings, png_bytes: bytes) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=png_bytes))
    app = create_app(settings, CardEngine(), httpx.AsyncClient(transport=transport))
    body = request_body(png_bytes)

    with TestClient(app) as test_client:
        response = test_client.post(
            f"/internal/v1/ocr-jobs/{body['ocrJobId']}/executions",
            headers={"X-Mate-Internal-Token": settings.internal_token.get_secret_value()},
            json=body,
        )

    payload = response.json()
    assert response.status_code == 200
    assert payload["status"] == "FAILED"
    assert payload["failureCategory"] == "DOCUMENT_TYPE_MISMATCH"
    assert payload["detectedDocumentKind"] == "BUSINESS_REGISTRATION_CARD"
    assert payload["fields"]["businessNumber"]["value"] == "1000000009"
    assert len(payload["resultDigest"]) == 64


def test_rejects_missing_token_and_path_body_identity_mismatch(settings, png_bytes: bytes) -> None:
    app = create_app(
        settings, FakeEngine(), httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    )
    body = request_body(png_bytes)
    path = f"/internal/v1/ocr-jobs/{body['ocrJobId']}/executions"

    with TestClient(app) as test_client:
        assert test_client.post(path, json=body).status_code == 401
        body["ocrJobId"] = str(UUID(int=99))
        response = test_client.post(
            path,
            headers={"X-Mate-Internal-Token": settings.internal_token.get_secret_value()},
            json=body,
        )
        assert response.status_code == 422
        assert "signed-object" not in response.text


def test_validation_error_does_not_reflect_presigned_url_or_checksum(settings, png_bytes: bytes) -> None:
    app = create_app(
        settings, FakeEngine(), httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    )
    body = request_body(png_bytes)
    secret_url = "http://storage.local/" + "presigned-secret" * 400
    body["downloadUrl"] = secret_url
    path = f"/internal/v1/ocr-jobs/{body['ocrJobId']}/executions"

    with TestClient(app) as test_client:
        response = test_client.post(
            path,
            headers={"X-Mate-Internal-Token": settings.internal_token.get_secret_value()},
            json=body,
        )

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request"}
    assert "presigned-secret" not in response.text
    assert str(body["sha256"]) not in response.text


def test_readiness_stays_down_when_engine_load_fails(settings) -> None:
    app = create_app(
        settings, BrokenEngine(), httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    )

    with TestClient(app) as test_client:
        assert test_client.get("/internal/health/live").status_code == 200
        assert test_client.get("/internal/health/ready").status_code == 503


def test_timeout_degrades_readiness_until_replacement_loads_and_next_request_succeeds(
    settings, png_bytes: bytes
) -> None:
    context = multiprocessing.get_context("spawn")
    load_count = context.Value("i", 0)
    recognition_count = context.Value("i", 0)
    replacement_load_started = context.Event()
    allow_replacement_load = context.Event()
    engine = HangOnceRecoveringEngine(
        load_count,
        recognition_count,
        replacement_load_started,
        allow_replacement_load,
    )
    timeout_settings = settings.model_copy(
        update={
            "request_timeout_seconds": 0.5,
            "download_timeout_seconds": 0.1,
            "processing_timeout_seconds": 0.05,
            "worker_startup_timeout_seconds": 1,
        }
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=png_bytes)))
    app = create_app(timeout_settings, engine, client)
    body = request_body(png_bytes)
    path = f"/internal/v1/ocr-jobs/{body['ocrJobId']}/executions"
    headers = {"X-Mate-Internal-Token": timeout_settings.internal_token.get_secret_value()}

    try:
        with TestClient(app) as test_client:
            first = test_client.post(path, headers=headers, json=body)

            assert first.status_code == 200
            assert first.json()["failureCategory"] == "PROCESSING_TIMEOUT"
            assert replacement_load_started.wait(timeout=1)
            assert test_client.get("/internal/health/ready").status_code == 503

            allow_replacement_load.set()
            deadline = time.monotonic() + 1
            while test_client.get("/internal/health/ready").status_code != 200:
                assert time.monotonic() < deadline
                time.sleep(0.01)

            second = test_client.post(path, headers=headers, json=body)

            assert second.status_code == 200
            assert second.json()["status"] == "SUCCEEDED"
            assert recognition_count.value == 2
    finally:
        allow_replacement_load.set()
