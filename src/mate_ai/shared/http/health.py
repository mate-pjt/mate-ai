from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, Response, status


def create_health_router(is_ready: Callable[[], bool]) -> APIRouter:
    """Application 전체 liveness와 조립된 capability readiness를 노출한다."""
    router = APIRouter(include_in_schema=False)

    @router.get("/internal/health/live")
    async def liveness() -> dict[str, str]:
        return {"status": "UP"}

    @router.get("/internal/health/ready")
    async def readiness(response: Response) -> dict[str, str]:
        if not is_ready():
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return {"status": "DOWN"}
        return {"status": "UP"}

    return router
