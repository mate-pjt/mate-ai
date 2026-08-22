from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


async def sanitized_validation_error(_: Request, __: Exception) -> JSONResponse:
    """검증 오류에서 URL·checksum 같은 요청 원문을 반사하지 않는다."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": "Invalid request"},
    )


def install_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, sanitized_validation_error)
