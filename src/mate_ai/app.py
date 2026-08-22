from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from fastapi import FastAPI

from mate_ai.capabilities.business_registration_ocr.adapters.downloader import SecureDocumentDownloader
from mate_ai.capabilities.business_registration_ocr.adapters.providers.codex_cli import (
    CodexCliBusinessRegistrationOcrEngine,
)
from mate_ai.capabilities.business_registration_ocr.adapters.providers.paddle import PaddleOcrEngine
from mate_ai.capabilities.business_registration_ocr.api import create_ocr_router
from mate_ai.capabilities.business_registration_ocr.ports import OcrEngine
from mate_ai.capabilities.business_registration_ocr.service import OcrExecutionService
from mate_ai.capabilities.business_registration_ocr.worker.contracts import EngineInstanceFactory
from mate_ai.capabilities.business_registration_ocr.worker.supervisor import OcrWorkerSupervisor
from mate_ai.settings import OcrSettings
from mate_ai.shared.http.auth import InternalTokenAuthenticator
from mate_ai.shared.http.errors import install_exception_handlers
from mate_ai.shared.http.health import create_health_router


@dataclass
class RuntimeState:
    ocr_service: OcrExecutionService | None = None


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
        runtime.ocr_service = service
        try:
            await service.start()
            yield
        finally:
            runtime.ocr_service = None
            await service.close()
            if owned_client:
                await client.aclose()

    app = FastAPI(title="Mate AI", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    install_exception_handlers(app)
    app.include_router(create_health_router(lambda: runtime.ocr_service is not None and runtime.ocr_service.ready))
    app.include_router(
        create_ocr_router(
            lambda: runtime.ocr_service,
            InternalTokenAuthenticator(resolved_settings.internal_token),
        )
    )

    return app
