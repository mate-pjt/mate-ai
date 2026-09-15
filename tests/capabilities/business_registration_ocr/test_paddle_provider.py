from __future__ import annotations

import asyncio
import multiprocessing
import os
import time
from collections.abc import Iterator
from importlib.metadata import PackageNotFoundError
from io import BytesIO
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pypdf import PdfWriter

import mate_ai.capabilities.business_registration_ocr.adapters.providers.paddle as paddle_module
from mate_ai.app import create_app
from mate_ai.capabilities.business_registration_ocr.adapters.providers.paddle import PaddleOcrEngine
from mate_ai.capabilities.business_registration_ocr.contracts import (
    DetectedDocumentKind,
    ExecutionStatus,
    FailureCategory,
    FieldExtractionStatus,
)
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.processing.extractor import BusinessRegistrationExtractor
from mate_ai.capabilities.business_registration_ocr.processing.inspection import DocumentInspector
from mate_ai.capabilities.business_registration_ocr.worker.contracts import EngineInstanceFactory
from mate_ai.capabilities.business_registration_ocr.worker.supervisor import OcrWorkerSupervisor
from mate_ai.settings import OcrSettings


class FakePipeline:
    def __init__(self, result: list[dict[str, Any]]) -> None:
        self.result = result
        self.predict_calls = 0
        self.warmup_calls = 0
        self.warmup_result = synthetic_warmup_result()

    def predict(self, image: Image.Image) -> list[dict[str, Any]]:
        if image.size == (640, 192):
            assert image.mode == "RGB"
            assert image.getextrema() == ((0, 255), (0, 255), (0, 255))
            self.warmup_calls += 1
            return self.warmup_result
        assert image.size == (300, 300)
        self.predict_calls += 1
        return self.result


def synthetic_warmup_result() -> list[dict[str, Any]]:
    return [{"rec_texts": ["WARMUP"], "rec_scores": [0.99], "rec_polys": [[[0, 0], [120, 0], [120, 32], [0, 32]]]}]


def install_gpu_runtime(monkeypatch: pytest.MonkeyPatch) -> Mock:
    def installed_version(distribution: str) -> str:
        if distribution == "paddlepaddle":
            raise PackageNotFoundError(distribution)
        return {"paddleocr": "3.7.0", "paddlepaddle-gpu": "3.3.1"}[distribution]

    runtime = Mock()
    runtime.is_compiled_with_cuda.return_value = True
    runtime.device.cuda.device_count.return_value = 1
    runtime.device.get_device.return_value = "gpu:0"
    monkeypatch.setattr(paddle_module, "version", installed_version)
    monkeypatch.setattr(paddle_module, "import_module", Mock(return_value=runtime))
    return runtime


def engine_with(
    monkeypatch: pytest.MonkeyPatch,
    result: list[dict[str, Any]],
) -> tuple[PaddleOcrEngine, dict[str, Any], FakePipeline]:
    install_gpu_runtime(monkeypatch)
    captured: dict[str, Any] = {}
    pipeline = FakePipeline(result)

    def factory(**kwargs: Any) -> FakePipeline:
        captured.update(kwargs)
        return pipeline

    engine = PaddleOcrEngine(factory, lambda image: image)
    return engine, captured, pipeline


def document_result(title: str, *, issue_date_score: float = 0.95) -> list[dict[str, Any]]:
    texts = [
        title,
        "사업자등록번호",
        "100-00-00009",
        "대표자",
        "테스트대표",
        "개업연월일",
        "20200101",
        "발급일",
        "20260820",
        "상호(법인명)",
        "주식회사 테스트",
        "사업장 소재지",
        "서울특별시 중구 세종대로 1",
    ]
    scores = [0.95] * len(texts)
    scores[8] = issue_date_score
    positions = (
        (0, 0, 100),
        (0, 40, 100),
        (130, 40, 100),
        (0, 80, 100),
        (130, 80, 100),
        (0, 120, 100),
        (130, 120, 100),
        (0, 160, 100),
        (130, 160, 100),
        (0, 200, 100),
        (130, 200, 160),
        (0, 240, 100),
        (130, 240, 260),
    )
    polygons = [
        [[left, top], [left + width, top], [left + width, top + 20], [left, top + 20]]
        for left, top, width in positions
    ]
    return [{"rec_texts": texts, "rec_scores": scores, "rec_polys": polygons}]


def test_loads_korean_v5_once_and_translates_official_result_arrays(monkeypatch: pytest.MonkeyPatch) -> None:
    result = [
        {
            "rec_texts": ["합성문자"],
            "rec_scores": [0.91],
            "rec_polys": [[[10, 20], [110, 20], [110, 50], [10, 50]]],
        }
    ]
    engine, captured, pipeline = engine_with(monkeypatch, result)

    engine.load()
    engine.load()
    tokens = engine.recognize(Image.new("RGB", (300, 300)))

    assert captured == {
        "lang": "korean",
        "ocr_version": "PP-OCRv5",
        "device": "gpu:0",
        "use_doc_orientation_classify": True,
        "use_doc_unwarping": False,
        "use_textline_orientation": True,
    }
    assert pipeline.predict_calls == 1
    assert pipeline.warmup_calls == 1
    assert len(tokens) == 1
    assert tokens[0].confidence == 0.91
    assert (tokens[0].left, tokens[0].top, tokens[0].right, tokens[0].bottom) == (10, 20, 110, 50)
    assert "합성문자" not in repr(tokens[0])


@pytest.mark.parametrize(
    "packages",
    [
        {"paddlepaddle": "3.3.1", "paddlepaddle-gpu": "3.3.1", "paddleocr": "3.7.0"},
        {"paddlepaddle": "3.3.1", "paddleocr": "3.7.0"},
        {"paddleocr": "3.7.0"},
        {"paddlepaddle-gpu": "3.3.0", "paddleocr": "3.7.0"},
        {"paddlepaddle-gpu": "3.3.1", "paddleocr": "3.6.0"},
        {"paddlepaddle-gpu": "3.3.1"},
    ],
)
def test_rejects_missing_mismatched_or_conflicting_packages_before_import(
    monkeypatch: pytest.MonkeyPatch, packages: dict[str, str]
) -> None:
    install_gpu_runtime(monkeypatch)

    def installed_version(distribution: str) -> str:
        if distribution not in packages:
            raise PackageNotFoundError(distribution)
        return packages[distribution]

    monkeypatch.setattr(paddle_module, "version", installed_version)
    factory = Mock()
    engine = PaddleOcrEngine(factory)

    with pytest.raises(OcrFailure) as captured:
        engine.load()

    assert captured.value.category is FailureCategory.ENGINE_UNAVAILABLE
    paddle_module.import_module.assert_not_called()
    factory.assert_not_called()


@pytest.mark.parametrize("failure", ["import", "cuda", "no-gpu", "device-count", "set-device", "cpu-selected"])
def test_gpu_initialization_failure_never_attempts_a_cpu_pipeline(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    runtime = install_gpu_runtime(monkeypatch)
    if failure == "import":
        paddle_module.import_module.side_effect = RuntimeError("synthetic vendor detail")
    elif failure == "cuda":
        runtime.is_compiled_with_cuda.return_value = False
    elif failure == "no-gpu":
        runtime.device.cuda.device_count.return_value = 0
    elif failure == "device-count":
        runtime.device.cuda.device_count.side_effect = RuntimeError("synthetic vendor detail")
    elif failure == "set-device":
        runtime.device.set_device.side_effect = RuntimeError("synthetic vendor detail")
    else:
        runtime.device.get_device.return_value = "cpu"
    factory = Mock()
    engine = PaddleOcrEngine(factory)

    with pytest.raises(OcrFailure) as captured:
        engine.load()

    assert captured.value.category is FailureCategory.ENGINE_UNAVAILABLE
    assert "synthetic vendor detail" not in str(captured.value)
    factory.assert_not_called()
    runtime.device.synchronize.assert_not_called()
    with pytest.raises(OcrFailure):
        engine.recognize(Image.new("RGB", (300, 300)))


def test_readiness_requires_consuming_lazy_predictions_then_synchronizing(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = install_gpu_runtime(monkeypatch)
    events: list[str] = []

    class LazyPipeline:
        def predict(self, image: Image.Image) -> Iterator[dict[str, Any]]:
            assert image.size == (640, 192)
            events.append("predict")
            yield from synthetic_warmup_result()
            events.append("consumed")

    factory = Mock(return_value=LazyPipeline())
    runtime.device.set_device.side_effect = lambda _: events.append("device")
    runtime.device.synchronize.side_effect = lambda _: events.append("synchronize")
    engine = PaddleOcrEngine(factory, lambda image: image)

    engine.load()
    engine.load()

    assert events == ["device", "predict", "consumed", "synchronize"]
    factory.assert_called_once()
    assert factory.call_args.kwargs["device"] == "gpu:0"
    runtime.device.set_device.assert_called_once_with("gpu:0")
    runtime.device.synchronize.assert_called_once_with("gpu:0")


@pytest.mark.parametrize("failure", ["factory", "predict", "empty", "malformed", "synchronize", "cpu-selected"])
def test_failed_warmup_cannot_leave_a_usable_pipeline_and_retry_starts_fresh(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    runtime = install_gpu_runtime(monkeypatch)
    bad_pipeline = FakePipeline(synthetic_warmup_result())
    good_pipeline = FakePipeline(synthetic_warmup_result())
    factory = Mock(side_effect=[bad_pipeline, good_pipeline])
    engine = PaddleOcrEngine(factory, lambda image: image)

    def lazy_failure(image: Image.Image) -> Iterator[dict[str, Any]]:
        assert image.size == (640, 192)
        yield from synthetic_warmup_result()
        raise RuntimeError("synthetic vendor detail")

    if failure == "factory":
        factory.side_effect = [RuntimeError("synthetic vendor detail"), good_pipeline]
    elif failure == "predict":
        monkeypatch.setattr(bad_pipeline, "predict", lazy_failure)
    elif failure == "empty":
        bad_pipeline.warmup_result = [{"rec_texts": [], "rec_scores": [], "rec_polys": []}]
    elif failure == "malformed":
        bad_pipeline.warmup_result = [{"rec_texts": ["x"], "rec_scores": [], "rec_polys": []}]
    elif failure == "synchronize":
        runtime.device.synchronize.side_effect = [RuntimeError("synthetic vendor detail"), None]
    else:
        runtime.device.get_device.side_effect = ["gpu:0", "cpu", "gpu:0", "gpu:0"]

    with pytest.raises(OcrFailure) as captured:
        engine.load()

    assert captured.value.category is FailureCategory.ENGINE_UNAVAILABLE
    assert "synthetic vendor detail" not in str(captured.value)
    assert factory.call_count == 1
    with pytest.raises(OcrFailure):
        engine.recognize(Image.new("RGB", (300, 300)))

    engine.load()

    assert factory.call_count == 2
    assert all(call.kwargs["device"] == "gpu:0" for call in factory.call_args_list)
    assert good_pipeline.warmup_calls == 1
    assert len(engine.recognize(Image.new("RGB", (300, 300)))) == 1


class ControlledPaddleEngine(PaddleOcrEngine):
    """spawn된 child에서도 실제 provider load를 fake GPU와 합성 pipeline으로 실행한다."""

    def __init__(self, stage: str, started: Any = None, proceed: Any = None) -> None:
        super().__init__(self.create_pipeline, self.keep_image)
        self.stage = stage
        self.started = started
        self.proceed = proceed

    @staticmethod
    def keep_image(image: Image.Image) -> Image.Image:
        return image

    def load(self) -> None:
        with pytest.MonkeyPatch.context() as monkeypatch:
            runtime = install_gpu_runtime(monkeypatch)
            if self.stage == "gpu-error":
                runtime.device.cuda.device_count.return_value = 0
            runtime.device.synchronize.side_effect = self.synchronize
            super().load()

    def create_pipeline(self, **kwargs: Any) -> ControlledPipeline:
        assert kwargs["device"] == "gpu:0"
        return ControlledPipeline(self)

    def synchronize(self, device: str) -> None:
        assert device == "gpu:0"
        self.gate("synchronize")

    def gate(self, stage: str) -> None:
        if self.stage == f"{stage}-error":
            raise RuntimeError("synthetic vendor detail")
        if self.stage == f"{stage}-timeout":
            self.started.set()
            # 강제 종료할 child는 부모가 나중에 획득할 Event 잠금을 보유하지 않는다.
            while True:
                time.sleep(60)
        if self.stage == stage:
            self.started.set()
            if not self.proceed.wait(timeout=10):
                raise RuntimeError("synthetic test gate timed out")


class ControlledPipeline:
    def __init__(self, engine: ControlledPaddleEngine) -> None:
        self.engine = engine

    def predict(self, image: Image.Image) -> Iterator[dict[str, Any]]:
        assert image.size == (640, 192)
        yield from synthetic_warmup_result()
        self.engine.gate("predict")


@pytest.mark.parametrize("stage", ["predict", "synchronize"])
async def test_worker_is_unready_until_gpu_warmup_and_synchronization_finish(
    settings: OcrSettings, stage: str
) -> None:
    context = multiprocessing.get_context("spawn")
    started = context.Event()
    proceed = context.Event()
    worker = OcrWorkerSupervisor(
        settings.model_copy(update={"worker_startup_timeout_seconds": 5}),
        EngineInstanceFactory(ControlledPaddleEngine(stage, started, proceed)),
        termination_grace_seconds=0.1,
    )
    start_task = asyncio.create_task(worker.start())
    try:
        assert await asyncio.to_thread(started.wait, 3)
        assert not start_task.done()
        assert not worker.ready

        proceed.set()

        assert await asyncio.wait_for(start_task, timeout=3)
        assert worker.ready
        pid = worker.worker_pid
    finally:
        proceed.set()
        await worker.close()
        await start_task

    assert not worker.ready
    assert pid not in {child.pid for child in multiprocessing.active_children()}


async def test_gpu_warmup_timeout_reaps_child_without_readiness(settings: OcrSettings) -> None:
    context = multiprocessing.get_context("spawn")
    started = context.Event()
    worker = OcrWorkerSupervisor(
        settings.model_copy(update={"worker_startup_timeout_seconds": 1, "worker_recovery_delay_seconds": 60}),
        EngineInstanceFactory(ControlledPaddleEngine("predict-timeout", started)),
        termination_grace_seconds=0.1,
    )
    start_task = asyncio.create_task(worker.start())
    try:
        assert await asyncio.to_thread(started.wait, 3)
        pid = worker.worker_pid

        assert not await asyncio.wait_for(start_task, timeout=3)
        assert not worker.ready
        assert worker.worker_pid is None
        assert pid not in {child.pid for child in multiprocessing.active_children()}
    finally:
        await worker.close()
        await start_task


@pytest.mark.parametrize("stage", ["gpu-error", "predict-error", "synchronize-error"])
def test_gpu_startup_failures_keep_http_readiness_down_without_vendor_details(
    settings: OcrSettings, stage: str, capfd: pytest.CaptureFixture[str]
) -> None:
    app = create_app(
        settings.model_copy(update={"worker_recovery_delay_seconds": 60}),
        ControlledPaddleEngine(stage),
        httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500))),
    )

    with TestClient(app) as client:
        assert client.get("/internal/health/live").status_code == 200
        readiness = client.get("/internal/health/ready")
        assert readiness.status_code == 503
        assert "synthetic vendor detail" not in readiness.text

    output = capfd.readouterr()
    assert "synthetic vendor detail" not in output.out + output.err


@pytest.mark.parametrize(
    ("title", "kind", "status", "category"),
    [
        (
            "사업자등록증명",
            DetectedDocumentKind.BUSINESS_REGISTRATION_CERTIFICATE,
            ExecutionStatus.SUCCEEDED,
            None,
        ),
        (
            "사업자등록증",
            DetectedDocumentKind.BUSINESS_REGISTRATION_CARD,
            ExecutionStatus.FAILED,
            FailureCategory.DOCUMENT_TYPE_MISMATCH,
        ),
    ],
)
def test_official_tokens_use_the_same_common_document_contract(
    monkeypatch: pytest.MonkeyPatch,
    title: str,
    kind: DetectedDocumentKind,
    status: ExecutionStatus,
    category: FailureCategory | None,
) -> None:
    engine, _, _ = engine_with(monkeypatch, document_result(title))
    engine.load()

    tokens = engine.recognize(Image.new("RGB", (300, 300)))
    result = BusinessRegistrationExtractor().extract(tokens, 0.8)

    assert result.detected_document_kind is kind
    assert result.status is status
    assert result.failure_category is category
    assert result.fields.company_name.value == "주식회사 테스트"
    assert result.fields.business_address.value == "서울특별시 중구 세종대로 1"


def test_vendor_score_is_bounded_evidence_and_low_field_score_cannot_succeed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, _, _ = engine_with(monkeypatch, document_result("사업자등록증명", issue_date_score=0.79))
    engine.load()

    result = BusinessRegistrationExtractor().extract(engine.recognize(Image.new("RGB", (300, 300))), 0.8)

    assert result.failure_category is FailureCategory.LOW_CONFIDENCE
    assert result.fields.issue_date.value == "20260820"
    assert result.fields.issue_date.confidence == 0.79
    assert result.fields.issue_date.status is FieldExtractionStatus.LOW_CONFIDENCE


def test_low_business_address_vendor_score_cannot_succeed(monkeypatch: pytest.MonkeyPatch) -> None:
    vendor_result = document_result("사업자등록증명")
    vendor_result[0]["rec_scores"][12] = 0.79
    engine, _, _ = engine_with(monkeypatch, vendor_result)
    engine.load()

    result = BusinessRegistrationExtractor().extract(engine.recognize(Image.new("RGB", (300, 300))), 0.8)

    assert result.failure_category is FailureCategory.LOW_CONFIDENCE
    assert result.fields.business_address.value == "서울특별시 중구 세종대로 1"
    assert result.fields.business_address.confidence == 0.79
    assert result.fields.business_address.status is FieldExtractionStatus.LOW_CONFIDENCE


@pytest.mark.parametrize(
    "result",
    [
        [{"rec_texts": ["x"], "rec_scores": [], "rec_polys": []}],
        [{"rec_texts": ["x"], "rec_scores": [float("nan")], "rec_polys": [[[0, 0]] * 4]}],
        [{"rec_texts": ["x"], "rec_scores": [0.9], "rec_polys": [[[0, 0]] * 3]}],
    ],
)
def test_malformed_vendor_result_is_retryable_engine_failure(
    monkeypatch: pytest.MonkeyPatch,
    result: list[dict[str, Any]],
) -> None:
    engine, _, _ = engine_with(monkeypatch, result)
    engine.load()

    with pytest.raises(OcrFailure) as captured:
        engine.recognize(Image.new("RGB", (300, 300)))

    assert captured.value.category == FailureCategory.ENGINE_UNAVAILABLE


@pytest.mark.paddle_smoke
@pytest.mark.skipif(os.getenv("MATE_OCR_RUN_PADDLE_SMOKE") != "1", reason="real model smoke is opt-in")
def test_real_paddle_model_accepts_synthetic_image_and_pdf(settings: OcrSettings) -> None:
    image = Image.new("RGB", (800, 400), "white")
    ImageDraw.Draw(image).text((40, 120), "MATE OCR SYNTHETIC 20260812", fill="black")
    image_output = BytesIO()
    image.save(image_output, format="PNG")

    pdf_writer = PdfWriter()
    pdf_writer.add_blank_page(width=612, height=792)
    pdf_output = BytesIO()
    pdf_writer.write(pdf_output)

    inspector = DocumentInspector(settings)
    prepared_documents = (
        inspector.inspect(image_output.getvalue(), "image/png"),
        inspector.inspect(pdf_output.getvalue(), "application/pdf"),
    )
    engine = PaddleOcrEngine()

    engine.load()
    results = [engine.recognize(prepared.image) for prepared in prepared_documents]

    assert [prepared.detected_content_type for prepared in prepared_documents] == ["image/png", "application/pdf"]
    assert all(isinstance(result, list) for result in results)
