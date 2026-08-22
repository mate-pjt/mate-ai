from __future__ import annotations

import asyncio
import multiprocessing
import os
import signal
import threading
import time
from dataclasses import dataclass
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from PIL import Image, ImageDraw

import mate_ai.capabilities.business_registration_ocr.worker.supervisor as worker_module
from mate_ai.capabilities.business_registration_ocr.contracts import (
    DocumentType,
    ExecutionStatus,
    FailureCategory,
    OcrExecutionRequest,
    OcrToken,
)
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.service import OcrExecutionService
from mate_ai.capabilities.business_registration_ocr.worker.supervisor import OcrWorkerSupervisor
from mate_ai.settings import OcrSettings


class FixedDownloader:
    def __init__(self, body: bytes) -> None:
        self._body = body

    async def download(self, _url: str, _expected_sha256: str) -> bytes:
        return self._body


@dataclass(frozen=True)
class HangOnceEngineFactory:
    load_count: Any
    recognition_count: Any
    replacement_load_started: Any
    allow_replacement_load: Any

    def __call__(self) -> HangOnceEngine:
        return HangOnceEngine(
            self.load_count,
            self.recognition_count,
            self.replacement_load_started,
            self.allow_replacement_load,
        )


class HangOnceEngine:
    name = "synthetic"
    engine_version = "test"
    model_version = "test"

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

    def recognize(self, _image: Image.Image) -> list[OcrToken]:
        with self._recognition_count.get_lock():
            self._recognition_count.value += 1
            recognition_number = self._recognition_count.value
        if recognition_number == 1:
            while True:
                time.sleep(60)
        return successful_tokens()


@dataclass(frozen=True)
class FailFirstLoadEngineFactory:
    load_count: Any

    def __call__(self) -> FailFirstLoadEngine:
        return FailFirstLoadEngine(self.load_count)


class FailFirstLoadEngine:
    name = "synthetic"
    engine_version = "test"
    model_version = "test"

    def __init__(self, load_count: Any) -> None:
        self._load_count = load_count

    def load(self) -> None:
        with self._load_count.get_lock():
            self._load_count.value += 1
            load_number = self._load_count.value
        if load_number == 1:
            raise RuntimeError("synthetic first load failure")

    def recognize(self, _image: Image.Image) -> list[OcrToken]:
        return successful_tokens()


@dataclass(frozen=True)
class CountingEngineFactory:
    load_count: Any

    def __call__(self) -> CountingEngine:
        return CountingEngine(self.load_count)


class CountingEngine:
    name = "synthetic"
    engine_version = "test"
    model_version = "test"

    def __init__(self, load_count: Any) -> None:
        self._load_count = load_count

    def load(self) -> None:
        with self._load_count.get_lock():
            self._load_count.value += 1

    def recognize(self, _image: Image.Image) -> list[OcrToken]:
        return successful_tokens()


@dataclass(frozen=True)
class BlockingLoadEngineFactory:
    load_started: Any
    allow_load: Any

    def __call__(self) -> BlockingLoadEngine:
        return BlockingLoadEngine(self.load_started, self.allow_load)


class BlockingLoadEngine:
    name = "synthetic"
    engine_version = "test"
    model_version = "test"

    def __init__(self, load_started: Any, allow_load: Any) -> None:
        self._load_started = load_started
        self._allow_load = allow_load

    def load(self) -> None:
        self._load_started.value = 1
        while not self._allow_load.value:
            time.sleep(0.01)

    def recognize(self, _image: Image.Image) -> list[OcrToken]:
        return successful_tokens()


@dataclass(frozen=True)
class IgnoreSigtermHangOnceEngineFactory:
    recognition_count: Any

    def __call__(self) -> IgnoreSigtermHangOnceEngine:
        return IgnoreSigtermHangOnceEngine(self.recognition_count)


class IgnoreSigtermHangOnceEngine:
    name = "synthetic"
    engine_version = "test"
    model_version = "test"

    def __init__(self, recognition_count: Any) -> None:
        self._recognition_count = recognition_count

    def load(self) -> None:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)

    def recognize(self, _image: Image.Image) -> list[OcrToken]:
        with self._recognition_count.get_lock():
            self._recognition_count.value += 1
            recognition_number = self._recognition_count.value
        if recognition_number == 1:
            while True:
                time.sleep(60)
        return successful_tokens()


@dataclass(frozen=True)
class FailOnceRecognitionEngineFactory:
    recognition_count: Any
    failure_category: FailureCategory

    def __call__(self) -> FailOnceRecognitionEngine:
        return FailOnceRecognitionEngine(self.recognition_count, self.failure_category)


class FailOnceRecognitionEngine:
    name = "synthetic"
    engine_version = "test"
    model_version = "test"

    def __init__(self, recognition_count: Any, failure_category: FailureCategory) -> None:
        self._recognition_count = recognition_count
        self._failure_category = failure_category

    def load(self) -> None:
        return None

    def recognize(self, _image: Image.Image) -> list[OcrToken]:
        with self._recognition_count.get_lock():
            self._recognition_count.value += 1
            recognition_number = self._recognition_count.value
        if recognition_number == 1:
            if self._failure_category == FailureCategory.ENGINE_UNAVAILABLE:
                raise OcrFailure(self._failure_category)
            raise RuntimeError("synthetic internal failure")
        return successful_tokens()


class FailSecondSpawnSupervisor(OcrWorkerSupervisor):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.spawn_attempts = 0

    def _spawn_worker(self) -> asyncio.Task[bool]:
        self.spawn_attempts += 1
        if self.spawn_attempts == 2:
            raise OSError("synthetic replacement spawn failure")
        return super()._spawn_worker()


@pytest.mark.asyncio
async def test_hard_timeout_replaces_hung_worker_and_later_request_succeeds() -> None:
    context = multiprocessing.get_context("spawn")
    load_count = context.Value("i", 0)
    recognition_count = context.Value("i", 0)
    replacement_load_started = context.Event()
    allow_replacement_load = context.Event()
    settings = OcrSettings(
        environment="test",
        internal_token="t" * 32,
        download_allowed_hosts=frozenset({"storage.local"}),
        allow_http_download=True,
        minimum_confidence=0.8,
        request_timeout_seconds=0.5,
        download_timeout_seconds=0.1,
        processing_timeout_seconds=0.05,
        worker_startup_timeout_seconds=1,
    )
    factory = HangOnceEngineFactory(
        load_count,
        recognition_count,
        replacement_load_started,
        allow_replacement_load,
    )
    worker = OcrWorkerSupervisor(
        settings,
        factory,
        process_context=context,
        termination_grace_seconds=0.05,
    )
    service = OcrExecutionService(settings, FixedDownloader(png_bytes()), worker)

    try:
        assert await service.start()
        first_worker_pid = service.worker_pid
        assert first_worker_pid is not None
        assert service.ready

        first = await asyncio.wait_for(service.execute(request(1)), timeout=1)

        assert first.status == ExecutionStatus.FAILED
        assert first.failure_category == FailureCategory.PROCESSING_TIMEOUT
        with pytest.raises(ProcessLookupError):
            os.kill(first_worker_pid, 0)
        assert await asyncio.to_thread(replacement_load_started.wait, 1)
        assert not service.ready
        assert service.worker_pid is not None
        assert service.worker_pid != first_worker_pid

        allow_replacement_load.set()
        assert await service.wait_until_ready(1)
        assert service.ready

        second = await asyncio.wait_for(service.execute(request(2)), timeout=1)

        assert second.status == ExecutionStatus.SUCCEEDED
        assert second.failure_category is None
        assert recognition_count.value == 2
    finally:
        allow_replacement_load.set()
        await service.close()


@pytest.mark.asyncio
async def test_sigterm_ignoring_worker_uses_kill_fallback_and_recovers() -> None:
    context = multiprocessing.get_context("spawn")
    recognition_count = context.Value("i", 0)
    settings = worker_settings()
    worker = OcrWorkerSupervisor(
        settings,
        IgnoreSigtermHangOnceEngineFactory(recognition_count),
        process_context=context,
        termination_grace_seconds=0.05,
    )
    service = OcrExecutionService(settings, FixedDownloader(png_bytes()), worker)

    try:
        assert await service.start()
        first_worker_pid = service.worker_pid
        assert first_worker_pid is not None

        first = await service.execute(request(10))

        assert first.failure_category == FailureCategory.PROCESSING_TIMEOUT
        with pytest.raises(ProcessLookupError):
            os.kill(first_worker_pid, 0)
        assert await service.wait_until_ready(2)
        assert service.worker_pid is not None
        assert service.worker_pid != first_worker_pid

        second = await service.execute(request(11))

        assert second.status == ExecutionStatus.SUCCEEDED
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_transient_replacement_spawn_failure_enters_recovery_loop() -> None:
    context = multiprocessing.get_context("spawn")
    load_count = context.Value("i", 0)
    recognition_count = context.Value("i", 0)
    replacement_load_started = context.Event()
    allow_replacement_load = context.Event()
    allow_replacement_load.set()
    settings = worker_settings()
    worker = FailSecondSpawnSupervisor(
        settings,
        HangOnceEngineFactory(
            load_count,
            recognition_count,
            replacement_load_started,
            allow_replacement_load,
        ),
        process_context=context,
        termination_grace_seconds=0.05,
    )
    service = OcrExecutionService(settings, FixedDownloader(png_bytes()), worker)

    try:
        assert await service.start()

        first = await service.execute(request(20))

        assert first.failure_category == FailureCategory.PROCESSING_TIMEOUT
        assert await service.wait_until_ready(2)
        assert worker.spawn_attempts >= 3

        second = await service.execute(request(21))

        assert second.status == ExecutionStatus.SUCCEEDED
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure_category",
    [FailureCategory.ENGINE_UNAVAILABLE, FailureCategory.INTERNAL_ERROR],
)
async def test_engine_and_internal_failures_replace_worker(
    failure_category: FailureCategory,
) -> None:
    context = multiprocessing.get_context("spawn")
    recognition_count = context.Value("i", 0)
    settings = worker_settings()
    worker = OcrWorkerSupervisor(
        settings,
        FailOnceRecognitionEngineFactory(recognition_count, failure_category),
        process_context=context,
        termination_grace_seconds=0.05,
    )
    service = OcrExecutionService(settings, FixedDownloader(png_bytes()), worker)

    try:
        assert await service.start()
        first_worker_pid = service.worker_pid
        assert first_worker_pid is not None

        first = await service.execute(request(30))

        assert first.status == ExecutionStatus.FAILED
        assert first.failure_category == failure_category
        with pytest.raises(ProcessLookupError):
            os.kill(first_worker_pid, 0)
        assert await service.wait_until_ready(2)
        assert service.worker_pid is not None
        assert service.worker_pid != first_worker_pid

        second = await service.execute(request(31))

        assert second.status == ExecutionStatus.SUCCEEDED
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_document_failure_keeps_healthy_worker() -> None:
    context = multiprocessing.get_context("spawn")
    load_count = context.Value("i", 0)
    settings = worker_settings()
    worker = OcrWorkerSupervisor(
        settings,
        CountingEngineFactory(load_count),
        process_context=context,
        termination_grace_seconds=0.05,
    )

    try:
        assert await worker.start()
        worker_pid = worker.worker_pid
        assert worker_pid is not None

        with pytest.raises(OcrFailure) as captured:
            await worker.execute(b"not-an-image", "image/png")

        assert captured.value.category == FailureCategory.UNSUPPORTED_ACTUAL_TYPE
        assert worker.ready
        assert worker.worker_pid == worker_pid
        await worker.execute(png_bytes(), "image/png")
        assert worker.worker_pid == worker_pid
    finally:
        await worker.close()


@pytest.mark.asyncio
@pytest.mark.skipif(not hasattr(signal, "SIGSTOP"), reason="requires POSIX process stop semantics")
async def test_cancel_during_blocked_send_reaps_sender_and_replaces_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = multiprocessing.get_context("spawn")
    load_count = context.Value("i", 0)
    settings = worker_settings()
    worker = OcrWorkerSupervisor(
        settings,
        CountingEngineFactory(load_count),
        process_context=context,
        termination_grace_seconds=0.05,
    )
    send_started = threading.Event()
    send_finished = threading.Event()
    original_send = worker_module._send_execute

    def tracked_send(connection: Any, body: bytes, content_type: str) -> None:
        send_started.set()
        try:
            original_send(connection, body, content_type)
        finally:
            send_finished.set()

    monkeypatch.setattr(worker_module, "_send_execute", tracked_send)

    try:
        assert await worker.start()
        first_worker_pid = worker.worker_pid
        assert first_worker_pid is not None
        first_connection = worker._connection
        assert first_connection is not None
        os.kill(first_worker_pid, signal.SIGSTOP)
        execution = asyncio.create_task(worker.execute(b"x" * (10 * 1024 * 1024), "image/png"))
        assert await asyncio.to_thread(send_started.wait, 1)

        execution.cancel()

        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(execution, timeout=2)
        assert await asyncio.to_thread(send_finished.wait, 1)
        assert worker._send_task is None
        assert first_connection.closed
        with pytest.raises(ProcessLookupError):
            os.kill(first_worker_pid, 0)
        assert await worker.wait_until_ready(2)
        assert worker._connection is not first_connection
    finally:
        await worker.close()


@pytest.mark.asyncio
async def test_initial_load_failure_recovers_readiness_and_serves_request() -> None:
    context = multiprocessing.get_context("spawn")
    load_count = context.Value("i", 0)
    settings = worker_settings()
    worker = OcrWorkerSupervisor(
        settings,
        FailFirstLoadEngineFactory(load_count),
        process_context=context,
        termination_grace_seconds=0.05,
    )
    service = OcrExecutionService(settings, FixedDownloader(png_bytes()), worker)

    try:
        assert not await service.start()
        assert not service.ready

        assert await service.wait_until_ready(2)
        assert service.ready
        assert load_count.value >= 2

        result = await service.execute(request(3))

        assert result.status == ExecutionStatus.SUCCEEDED
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_idle_worker_death_is_detected_and_recovers_readiness() -> None:
    context = multiprocessing.get_context("spawn")
    load_count = context.Value("i", 0)
    settings = worker_settings()
    worker = OcrWorkerSupervisor(
        settings,
        CountingEngineFactory(load_count),
        process_context=context,
        termination_grace_seconds=0.05,
    )
    service = OcrExecutionService(settings, FixedDownloader(png_bytes()), worker)

    try:
        assert await service.start()
        first_worker_pid = service.worker_pid
        assert first_worker_pid is not None

        os.kill(first_worker_pid, signal.SIGKILL)
        deadline = time.monotonic() + 2
        while service.worker_pid == first_worker_pid or not service.ready:
            assert time.monotonic() < deadline
            await asyncio.sleep(0.01)

        assert service.worker_pid is not None
        assert service.worker_pid != first_worker_pid
        assert load_count.value >= 2
        with pytest.raises(ProcessLookupError):
            os.kill(first_worker_pid, 0)
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_close_during_startup_cancels_watch_and_terminates_worker() -> None:
    context = multiprocessing.get_context("spawn")
    load_started = context.RawValue("b", 0)
    allow_load = context.RawValue("b", 0)
    settings = worker_settings(worker_startup_timeout_seconds=5)
    worker = OcrWorkerSupervisor(
        settings,
        BlockingLoadEngineFactory(load_started, allow_load),
        process_context=context,
        termination_grace_seconds=0.05,
    )
    start_task = asyncio.create_task(worker.start())

    try:
        deadline = time.monotonic() + 1
        while not load_started.value:
            assert time.monotonic() < deadline
            await asyncio.sleep(0.01)
        worker_pid = worker.worker_pid
        assert worker_pid is not None

        await asyncio.wait_for(worker.close(), timeout=1)

        assert not await asyncio.wait_for(start_task, timeout=0.2)
        assert worker.worker_pid is None
        assert not worker.ready
        with pytest.raises(ProcessLookupError):
            os.kill(worker_pid, 0)
    finally:
        allow_load.value = 1
        if not start_task.done():
            start_task.cancel()
        await worker.close()


def worker_settings(**updates: object) -> OcrSettings:
    values: dict[str, object] = {
        "environment": "test",
        "internal_token": "t" * 32,
        "download_allowed_hosts": frozenset({"storage.local"}),
        "allow_http_download": True,
        "minimum_confidence": 0.8,
        "request_timeout_seconds": 0.5,
        "download_timeout_seconds": 0.1,
        "processing_timeout_seconds": 0.05,
        "worker_startup_timeout_seconds": 1,
        "worker_recovery_delay_seconds": 0.01,
    }
    values.update(updates)
    return OcrSettings(**values)  # type: ignore[arg-type]


def successful_tokens() -> list[OcrToken]:
    return [
        OcrToken(text="사업자등록번호", confidence=0.95, left=0, top=0, right=100, bottom=20),
        OcrToken(text="100-00-00009", confidence=0.95, left=130, top=0, right=230, bottom=20),
        OcrToken(text="대표자", confidence=0.95, left=0, top=40, right=100, bottom=60),
        OcrToken(text="테스트", confidence=0.95, left=130, top=40, right=230, bottom=60),
        OcrToken(text="개업연월일", confidence=0.95, left=0, top=80, right=100, bottom=100),
        OcrToken(text="2026-08-13", confidence=0.95, left=130, top=80, right=230, bottom=100),
    ]


def png_bytes() -> bytes:
    output = BytesIO()
    image = Image.new("RGB", (300, 300), color="white")
    draw = ImageDraw.Draw(image)
    for top in range(25, 280, 25):
        draw.rectangle((25, top, 275, top + 3), fill="black")
    image.save(output, format="PNG")
    return output.getvalue()


def request(sequence: int) -> OcrExecutionRequest:
    return OcrExecutionRequest(
        ocr_job_id=UUID(int=sequence),
        document_id=UUID(int=100 + sequence),
        version_id=UUID(int=200 + sequence),
        attempt=1,
        document_type=DocumentType.BUSINESS_REGISTRATION,
        download_url="http://storage.local/document",
        sha256="0" * 64,
        content_type="image/png",
    )
