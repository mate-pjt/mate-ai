from __future__ import annotations

import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from mate_ocr.config import OcrSettings
from mate_ocr.downloader import SecureDocumentDownloader
from mate_ocr.engine import OcrEngine
from mate_ocr.engine_codex import CodexCliBusinessRegistrationOcrEngine
from mate_ocr.engine_paddle import PaddleOcrEngine
from mate_ocr.models import OcrExecutionRequest, OcrExecutionResponse
from mate_ocr.service import OcrExecutionService
from mate_ocr.worker import EngineInstanceFactory, OcrWorkerSupervisor


@dataclass
class RuntimeState:
    service: OcrExecutionService | None = None


@dataclass(frozen=True)
class ConfiguredEngineFactory:
    """환경 정책을 통과한 OCR provider를 worker 내부에서 생성한다."""

    settings: OcrSettings

    def __call__(self) -> OcrEngine:
        if self.settings.provider == "codex-cli":
            return CodexCliBusinessRegistrationOcrEngine(self.settings)
        return PaddleOcrEngine()


def create_app(
    settings: OcrSettings | None = None,
    engine: OcrEngine | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """의존성을 명시적으로 주입할 수 있는 내부 OCR 앱을 조립한다."""
    resolved_settings = settings or OcrSettings()  # type: ignore[call-arg]
    engine_factory = ConfiguredEngineFactory(resolved_settings) if engine is None else EngineInstanceFactory(engine)
    runtime = RuntimeState()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        owned_client = http_client is None
        client = http_client or httpx.AsyncClient(
            timeout=resolved_settings.download_timeout_seconds, follow_redirects=False
        )
        service = OcrExecutionService(
            resolved_settings,
            SecureDocumentDownloader(resolved_settings, client),
            OcrWorkerSupervisor(resolved_settings, engine_factory),
        )
        runtime.service = service
        try:
            await service.start()
            yield
        finally:
            runtime.service = None
            await service.close()
            if owned_client:
                await client.aclose()

    app = FastAPI(title="Mate OCR", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: object, __: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": "Invalid request"},
        )

    def authenticate(x_mate_internal_token: str = Header(default="")) -> None:
        expected = resolved_settings.internal_token.get_secret_value()
        if not hmac.compare_digest(x_mate_internal_token.encode(), expected.encode()):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

    @app.get("/internal/health/live", include_in_schema=False)
    async def liveness() -> dict[str, str]:
        return {"status": "UP"}

    @app.get("/internal/health/ready", include_in_schema=False)
    async def readiness(response: Response) -> dict[str, str]:
        if runtime.service is None or not runtime.service.ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return {"status": "DOWN"}
        return {"status": "UP"}

    @app.post(
        "/internal/v1/ocr-jobs/{ocr_job_id}/executions",
        response_model=OcrExecutionResponse,
        response_model_by_alias=True,
        dependencies=[Depends(authenticate)],
    )
    async def execute(ocr_job_id: UUID, request: OcrExecutionRequest) -> OcrExecutionResponse:
        if ocr_job_id != request.ocr_job_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid execution identity")
        if runtime.service is None or not runtime.service.ready:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Service unavailable")
        return await runtime.service.execute(request)

    return app
