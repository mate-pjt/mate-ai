from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from mate_ai.capabilities.business_registration_ocr.contracts import OcrExecutionRequest, OcrExecutionResponse
from mate_ai.capabilities.business_registration_ocr.service import OcrExecutionService


def create_ocr_router(
    service_provider: Callable[[], OcrExecutionService | None],
    authenticate: Callable[[], None],
) -> APIRouter:
    """기존 내부 OCR wire contract를 application service에 연결한다."""
    router = APIRouter(dependencies=[Depends(authenticate)])

    @router.post(
        "/internal/v1/ocr-jobs/{ocr_job_id}/executions",
        response_model=OcrExecutionResponse,
        response_model_by_alias=True,
    )
    async def execute(ocr_job_id: UUID, request: OcrExecutionRequest) -> OcrExecutionResponse:
        if ocr_job_id != request.ocr_job_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid execution identity")
        service = service_provider()
        if service is None or not service.ready:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Service unavailable")
        return await service.execute(request)

    return router
