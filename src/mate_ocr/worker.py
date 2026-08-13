from __future__ import annotations

import asyncio
import logging
import multiprocessing
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass
from multiprocessing.connection import Connection
from multiprocessing.context import BaseContext
from multiprocessing.process import BaseProcess
from typing import Final

from mate_ocr.config import OcrSettings
from mate_ocr.engine import OcrEngine
from mate_ocr.errors import OcrFailure
from mate_ocr.extractor import BusinessRegistrationExtractor
from mate_ocr.image_processing import DocumentImagePreprocessor
from mate_ocr.inspection import DocumentInspector
from mate_ocr.models import BusinessRegistrationFields, FailureCategory

_READY: Final = "ready"
_LOAD_FAILED: Final = "load_failed"
_EXECUTE: Final = "execute"
_SUCCEEDED: Final = "succeeded"
_FAILED: Final = "failed"
_SHUTDOWN: Final = "shutdown"
_WORKER_RESTART_FAILURES: Final = frozenset(
    {
        FailureCategory.ENGINE_UNAVAILABLE,
        FailureCategory.INTERNAL_ERROR,
    }
)

EngineFactory = Callable[[], OcrEngine]
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class EngineInstanceFactory:
    """테스트에서 주입한 가벼운 engine을 spawn worker 안에서 돌려준다."""

    engine: OcrEngine

    def __call__(self) -> OcrEngine:
        return self.engine


@dataclass(frozen=True)
class WorkerExecutionResult:
    detected_content_type: str
    page_count: int
    engine: str
    engine_version: str
    model_version: str
    fields: BusinessRegistrationFields


def _worker_main(connection: Connection, settings: OcrSettings, engine_factory: EngineFactory) -> None:
    """민감 문서의 parser와 OCR native runtime을 API 프로세스 밖에서 실행한다."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        engine = engine_factory()
        inspector = DocumentInspector(settings)
        image_preprocessor = DocumentImagePreprocessor(settings)
        extractor = BusinessRegistrationExtractor()
        engine.load()
    except BaseException:
        _send_safely(connection, (_LOAD_FAILED,))
        connection.close()
        return

    if not _send_safely(connection, (_READY,)):
        connection.close()
        return

    try:
        while True:
            try:
                command = connection.recv()
            except (EOFError, OSError):
                return
            if not isinstance(command, tuple) or not command:
                return
            if command[0] == _SHUTDOWN:
                return
            if command[0] != _EXECUTE or len(command) != 3:
                return

            _, content_type, expected_body_size = command
            if (
                not isinstance(content_type, str)
                or not isinstance(expected_body_size, int)
                or expected_body_size < 0
                or expected_body_size > settings.max_download_bytes
            ):
                return
            try:
                body = connection.recv_bytes(maxlength=settings.max_download_bytes)
            except (EOFError, OSError):
                return
            if len(body) != expected_body_size:
                return
            try:
                prepared = inspector.inspect(body, content_type)
                processed = image_preprocessor.process(prepared.image)
                tokens = engine.recognize(processed.image)
                fields = extractor.extract(tokens, float(settings.minimum_confidence))
                response = (
                    _SUCCEEDED,
                    WorkerExecutionResult(
                        detected_content_type=prepared.detected_content_type,
                        page_count=prepared.page_count,
                        engine=engine.name,
                        engine_version=engine.engine_version,
                        model_version=engine.model_version,
                        fields=fields,
                    ),
                )
            except OcrFailure as failure:
                response = (_FAILED, failure.category.value)
            except BaseException:
                response = (_FAILED, FailureCategory.INTERNAL_ERROR.value)
            if not _send_safely(connection, response):
                return
    finally:
        connection.close()


def _send_safely(connection: Connection, message: tuple[object, ...]) -> bool:
    try:
        connection.send(message)
        return True
    except (BrokenPipeError, EOFError, OSError):
        return False


def _send_execute(connection: Connection, body: bytes, content_type: str) -> None:
    connection.send((_EXECUTE, content_type, len(body)))
    connection.send_bytes(body)


async def _wait_until_readable(file_descriptor: int, timeout_seconds: float | None) -> bool:
    """Selector reader는 task 취소 시 즉시 제거되며 blocking poll thread를 남기지 않는다."""
    loop = asyncio.get_running_loop()
    readable = loop.create_future()

    def mark_readable() -> None:
        if not readable.done():
            readable.set_result(None)

    loop.add_reader(file_descriptor, mark_readable)
    try:
        if timeout_seconds is None:
            await readable
        else:
            async with asyncio.timeout(timeout_seconds):
                await readable
        return True
    except TimeoutError:
        return False
    finally:
        loop.remove_reader(file_descriptor)


async def _receive_message(connection: Connection, timeout_seconds: float) -> tuple[object, ...] | None:
    if not await _wait_until_readable(connection.fileno(), timeout_seconds):
        return None
    message = connection.recv()
    return message if isinstance(message, tuple) else None


class OcrWorkerSupervisor:
    """단일 OCR child를 감시하고 hard deadline 뒤 반드시 새 child로 교체한다."""

    def __init__(
        self,
        settings: OcrSettings,
        engine_factory: EngineFactory,
        *,
        process_context: BaseContext | None = None,
        termination_grace_seconds: float = 1.0,
    ) -> None:
        self._settings = settings
        self._engine_factory = engine_factory
        self._context = process_context or multiprocessing.get_context("spawn")
        self._termination_grace_seconds = termination_grace_seconds
        self._operation_lock = asyncio.Lock()
        self._ready_event = asyncio.Event()
        self._process: BaseProcess | None = None
        self._connection: Connection | None = None
        self._startup_task: asyncio.Task[bool] | None = None
        self._monitor_task: asyncio.Task[None] | None = None
        self._recovery_task: asyncio.Task[None] | None = None
        self._send_task: asyncio.Task[None] | None = None
        self._closed = False

    @property
    def ready(self) -> bool:
        return (
            self._ready_event.is_set()
            and self._process is not None
            and self._process.is_alive()
            and self._connection is not None
        )

    @property
    def worker_pid(self) -> int | None:
        return self._process.pid if self._process is not None else None

    async def start(self) -> bool:
        async with self._operation_lock:
            if self._closed:
                return False
            if self.ready:
                return True
            if self._startup_task is not None:
                startup_task = self._startup_task
            else:
                await self._discard_current(graceful=False)
                try:
                    startup_task = self._spawn_worker()
                except Exception:
                    self._schedule_recovery()
                    return False

        try:
            return await asyncio.shield(startup_task)
        except asyncio.CancelledError:
            if self._closed or startup_task.cancelled():
                return False
            raise

    async def wait_until_ready(self, timeout_seconds: float) -> bool:
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while not self.ready:
            self._ready_event.clear()
            if self.ready:
                return True
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            try:
                await asyncio.wait_for(self._ready_event.wait(), timeout=remaining)
            except TimeoutError:
                return False
        return True

    async def execute(self, body: bytes, content_type: str) -> WorkerExecutionResult:
        async with self._operation_lock:
            if not self.ready or self._connection is None:
                raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE)
            connection = self._connection
            timeout_seconds = self._settings.processing_timeout_seconds
            deadline = time.monotonic() + timeout_seconds
            try:
                send_task = asyncio.create_task(asyncio.to_thread(_send_execute, connection, body, content_type))
                self._send_task = send_task
                await asyncio.wait_for(
                    asyncio.shield(send_task),
                    timeout=timeout_seconds,
                )
                self._send_task = None
                remaining = deadline - time.monotonic()
                response = None if remaining <= 0 else await _receive_message(connection, remaining)
            except TimeoutError:
                await self._restart_after_failure()
                raise OcrFailure(FailureCategory.PROCESSING_TIMEOUT) from None
            except asyncio.CancelledError:
                await self._restart_after_failure()
                raise
            except (BrokenPipeError, EOFError, OSError):
                await self._restart_after_failure()
                raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE) from None

            if response is None:
                await self._restart_after_failure()
                raise OcrFailure(FailureCategory.PROCESSING_TIMEOUT)
            if len(response) == 2 and response[0] == _SUCCEEDED and isinstance(response[1], WorkerExecutionResult):
                return response[1]
            if len(response) == 2 and response[0] == _FAILED:
                try:
                    category = FailureCategory(str(response[1]))
                except ValueError:
                    category = FailureCategory.INTERNAL_ERROR
                if category in _WORKER_RESTART_FAILURES:
                    await self._restart_after_failure()
                raise OcrFailure(category)

            await self._restart_after_failure()
            raise OcrFailure(FailureCategory.ENGINE_UNAVAILABLE)

    async def close(self) -> None:
        async with self._operation_lock:
            self._closed = True
            recovery_task = self._recovery_task
            self._recovery_task = None
            await self._cancel_and_wait(recovery_task)
            await self._discard_current(graceful=True)

    async def _restart_after_failure(self) -> None:
        await self._discard_current(graceful=False)
        if not self._closed:
            try:
                self._spawn_worker()
            except Exception:
                _LOGGER.warning("OCR replacement worker spawn failed; scheduling recovery")
                self._schedule_recovery()

    def _spawn_worker(self) -> asyncio.Task[bool]:
        parent_connection, child_connection = self._context.Pipe(duplex=True)
        process = self._context.Process(
            target=_worker_main,
            args=(child_connection, self._settings, self._engine_factory),
            name="mate-ocr-worker",
        )
        try:
            process.start()
        except BaseException:
            parent_connection.close()
            child_connection.close()
            raise
        child_connection.close()
        self._process = process
        self._connection = parent_connection
        self._ready_event.clear()
        startup_task = asyncio.create_task(self._watch_startup(process, parent_connection))
        self._startup_task = startup_task
        return startup_task

    async def _watch_startup(self, process: BaseProcess, connection: Connection) -> bool:
        try:
            response = await _receive_message(connection, self._settings.worker_startup_timeout_seconds)
        except (EOFError, OSError, ValueError):
            response = None

        async with self._operation_lock:
            is_current = self._process is process and self._connection is connection and not self._closed
            if is_current and response == (_READY,) and process.is_alive():
                self._startup_task = None
                self._ready_event.set()
                self._monitor_task = asyncio.create_task(self._watch_idle_exit(process, connection))
                return True
            if is_current:
                await self._discard_current(graceful=False)
                self._schedule_recovery()
            return False

    async def _watch_idle_exit(self, process: BaseProcess, connection: Connection) -> None:
        try:
            await _wait_until_readable(process.sentinel, None)
        except (OSError, ValueError):
            pass

        async with self._operation_lock:
            is_current = self._process is process and self._connection is connection and not self._closed
            if is_current:
                await self._discard_current(graceful=False)
                self._schedule_recovery()

    def _schedule_recovery(self) -> None:
        if self._closed or self.ready:
            return
        if self._recovery_task is not None and not self._recovery_task.done():
            return
        self._recovery_task = asyncio.create_task(self._recover_worker())

    async def _recover_worker(self) -> None:
        try:
            while not self._closed and not self.ready:
                await asyncio.sleep(self._settings.worker_recovery_delay_seconds)
                async with self._operation_lock:
                    if self._closed or self.ready:
                        return
                    if self._startup_task is not None:
                        startup_task = self._startup_task
                    else:
                        await self._discard_current(graceful=False)
                        try:
                            startup_task = self._spawn_worker()
                        except Exception:
                            _LOGGER.warning("OCR worker process spawn failed; retrying")
                            continue
                try:
                    await asyncio.shield(startup_task)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    _LOGGER.warning("OCR worker startup watcher failed; retrying")
                    async with self._operation_lock:
                        if self._startup_task is startup_task:
                            await self._discard_current(graceful=False)
        finally:
            if self._recovery_task is asyncio.current_task():
                self._recovery_task = None

    async def _discard_current(self, *, graceful: bool) -> None:
        process = self._process
        connection = self._connection
        startup_task = self._startup_task
        monitor_task = self._monitor_task
        send_task = self._send_task
        self._process = None
        self._connection = None
        self._startup_task = None
        self._monitor_task = None
        self._send_task = None
        self._ready_event.clear()

        current_task = asyncio.current_task()
        if startup_task is not current_task:
            await self._cancel_and_wait(startup_task)
        if monitor_task is not current_task:
            await self._cancel_and_wait(monitor_task)
        if process is None:
            await self._settle_send_task(send_task, connection)
            if connection is not None:
                connection.close()
            return
        try:
            await asyncio.to_thread(self._stop_process, process, connection, graceful)
        finally:
            await self._settle_send_task(send_task, connection)
            if connection is not None:
                connection.close()
            process.close()

    async def _settle_send_task(
        self,
        send_task: asyncio.Task[None] | None,
        connection: Connection | None,
    ) -> None:
        """child 종료로 송신을 해제한 뒤 executor 작업까지 회수하고 pipe를 닫는다."""
        if send_task is None:
            return
        cleanup_timeout = max(0.5, self._termination_grace_seconds)
        if await self._wait_for_send_task(send_task, cleanup_timeout):
            return
        if connection is not None:
            connection.close()
        if not await self._wait_for_send_task(send_task, cleanup_timeout):
            _LOGGER.error("OCR worker pipe sender did not stop after process termination")

    @staticmethod
    async def _wait_for_send_task(send_task: asyncio.Task[None], timeout_seconds: float) -> bool:
        try:
            await asyncio.wait_for(asyncio.shield(send_task), timeout=timeout_seconds)
            return True
        except TimeoutError:
            return False
        except (BrokenPipeError, EOFError, OSError, ValueError):
            return True

    @staticmethod
    async def _cancel_and_wait(task: asyncio.Task[object] | None) -> None:
        if task is None or task is asyncio.current_task():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    def _stop_process(self, process: BaseProcess, connection: Connection | None, graceful: bool) -> None:
        if graceful and process.is_alive() and connection is not None:
            _send_safely(connection, (_SHUTDOWN,))
            process.join(self._termination_grace_seconds)
        if process.is_alive():
            process.terminate()
            process.join(self._termination_grace_seconds)
        if process.is_alive():
            process.kill()
            process.join(self._termination_grace_seconds)
