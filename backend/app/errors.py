"""One error shape for the whole API: {"detail": "...", "code": "..."}."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(self, status: int, detail: str, code: str, headers: dict | None = None, **extra) -> None:
        self.status, self.detail, self.code, self.headers, self.extra = status, detail, code, headers, extra


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return JSONResponse({"detail": exc.detail, "code": exc.code, **exc.extra},
                            status_code=exc.status, headers=exc.headers)

    # FastAPI answers bad input with 422 by default. In this API 422 means
    # "chat message blocked by moderation", so bad input gets 400 instead.
    @app.exception_handler(RequestValidationError)
    async def bad_input(_: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        return JSONResponse({"detail": f"Invalid {where or 'request'}: {first.get('msg', 'bad input')}",
                             "code": "bad_request"}, status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        return JSONResponse({"detail": exc.detail, "code": "http_error"}, status_code=exc.status_code)
