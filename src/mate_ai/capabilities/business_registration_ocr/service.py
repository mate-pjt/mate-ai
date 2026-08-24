from __future__ import annotations

import asyncio
import hashlib
import json
import time

from mate_ai.capabilities.business_registration_ocr.contracts import (
    ExecutionStatus,
    FailureCategory,
    OcrExecutionRequest,
    OcrExecutionResponse,
)
from mate_ai.capabilities.business_registration_ocr.errors import OcrFailure
from mate_ai.capabilities.business_registration_ocr.ports import DocumentDownloader, OcrWorker
from mate_ai.settings import OcrSettings


class OcrExecutionService:
    """다운로드·파일 검사·OCR·필드 추출을 한 동기 응답으로 조율한다."""

    def __init__(
        self,
        settings: OcrSettings,
        downloader: DocumentDownloader,
        worker: OcrWorker,
    ) -> None:
        self._settings = settings
        self._downloader = downloader
        self._worker = worker

    @property
    def ready(self) -> bool:
        return self._worker.ready

    @property
    def worker_pid(self) -> int | None:
        return self._worker.worker_pid

    async def start(self) -> bool:
        return await self._worker.start()

    async def wait_until_ready(self, timeout_seconds: float) -> bool:
        return await self._worker.wait_until_ready(timeout_seconds)

    async def close(self) -> None:
        await self._worker.close()

    async def execute(self, request: OcrExecutionRequest) -> OcrExecutionResponse:
        started_at = time.monotonic_ns()
        try:
            return await asyncio.wait_for(
                self._execute(request, started_at),
                timeout=self._settings.request_timeout_seconds,
            )
        except OcrFailure as failure:
            return self._failure(request, failure.category)
        except TimeoutError:
            return self._failure(request, FailureCategory.PROCESSING_TIMEOUT)
        except Exception:
            return self._failure(request, FailureCategory.INTERNAL_ERROR)

    async def _execute(self, request: OcrExecutionRequest, started_at: int) -> OcrExecutionResponse:
        body = await self._downloader.download(request.download_url, request.sha256)
        worker_result = await self._worker.execute(body, request.content_type)
        analysis = worker_result.analysis
        result = OcrExecutionResponse(
            ocr_job_id=request.ocr_job_id,
            document_id=request.document_id,
            version_id=request.version_id,
            sha256=request.sha256,
            status=analysis.status,
            detected_content_type=worker_result.detected_content_type,
            page_count=worker_result.page_count,
            engine=worker_result.engine,
            engine_version=worker_result.engine_version,
            model_version=worker_result.model_version,
            detected_document_kind=analysis.detected_document_kind,
            document_kind_confidence=analysis.document_kind_confidence,
            duration_ms=self._duration_ms(started_at),
            fields=analysis.fields,
            failure_category=analysis.failure_category,
            retryable=analysis.failure_category.retryable if analysis.failure_category is not None else False,
        )
        return result.model_copy(update={"result_digest": self._result_digest(result)})

    @staticmethod
    def _failure(request: OcrExecutionRequest, category: FailureCategory) -> OcrExecutionResponse:
        return OcrExecutionResponse(
            ocr_job_id=request.ocr_job_id,
            document_id=request.document_id,
            version_id=request.version_id,
            sha256=request.sha256,
            status=ExecutionStatus.FAILED,
            failure_category=category,
            retryable=category.retryable,
        )

    @staticmethod
    def _duration_ms(started_at: int) -> int:
        return max(0, (time.monotonic_ns() - started_at) // 1_000_000)

    @staticmethod
    def _result_digest(result: OcrExecutionResponse) -> str:
        canonical = result.model_dump(mode="json", by_alias=True, exclude={"duration_ms", "result_digest"})
        encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()
