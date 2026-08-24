from __future__ import annotations

import signal
from multiprocessing.connection import Connection

from mate_ai.capabilities.business_registration_ocr.contracts import FailureCategory
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.ports import OcrProcessingResult
from mate_ai.capabilities.business_registration_ocr.processing.extractor import BusinessRegistrationExtractor
from mate_ai.capabilities.business_registration_ocr.processing.image_processing import DocumentImagePreprocessor
from mate_ai.capabilities.business_registration_ocr.processing.inspection import DocumentInspector
from mate_ai.capabilities.business_registration_ocr.worker.contracts import (
    EXECUTE,
    FAILED,
    LOAD_FAILED,
    PROCESSED,
    READY,
    SHUTDOWN,
    EngineFactory,
)
from mate_ai.settings import OcrSettings


def worker_main(connection: Connection, settings: OcrSettings, engine_factory: EngineFactory) -> None:
    """민감 문서 parser와 OCR native runtime을 API process 밖에서 실행한다."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        engine = engine_factory()
        inspector = DocumentInspector(settings)
        image_preprocessor = DocumentImagePreprocessor(settings)
        extractor = BusinessRegistrationExtractor()
        engine.load()
    except BaseException:
        send_safely(connection, (LOAD_FAILED,))
        connection.close()
        return

    if not send_safely(connection, (READY,)):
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
            if command[0] == SHUTDOWN:
                return
            if command[0] != EXECUTE or len(command) != 3:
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
                analysis = extractor.extract(tokens, float(settings.minimum_confidence))
                response = (
                    PROCESSED,
                    OcrProcessingResult(
                        detected_content_type=prepared.detected_content_type,
                        page_count=prepared.page_count,
                        engine=engine.name,
                        engine_version=engine.engine_version,
                        model_version=engine.model_version,
                        analysis=analysis,
                    ),
                )
            except OcrFailure as failure:
                response = (FAILED, failure.category.value)
            except BaseException:
                response = (FAILED, FailureCategory.INTERNAL_ERROR.value)
            if not send_safely(connection, response):
                return
    finally:
        connection.close()


def send_safely(connection: Connection, message: tuple[object, ...]) -> bool:
    try:
        connection.send(message)
        return True
    except (BrokenPipeError, EOFError, OSError):
        return False


def send_execute(connection: Connection, body: bytes, content_type: str) -> None:
    connection.send((EXECUTE, content_type, len(body)))
    connection.send_bytes(body)
