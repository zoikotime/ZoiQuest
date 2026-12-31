"""One error shape for every response: {"error": {"code", "message", "requestId"}}."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as NoFreeConnection
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_id import current_request_id

log = logging.getLogger("zoiquest.api")


class ApiError(Exception):
    """An expected refusal. The message is shown to the user, so it never holds secrets."""

    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers  # such as Retry-After on a 429


def _body(code: str, message: str, details: list | None = None) -> dict:
    error = {"code": code, "message": message, "requestId": current_request_id()}
    if details:
        error["details"] = details
    return {"error": error}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(_body(exc.code, exc.message), status_code=exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"field": ".".join(str(p) for p in e["loc"][1:]), "problem": e["msg"]} for e in exc.errors()
        ]
        return JSONResponse(_body("invalid_request", "The request is not valid.", details), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else "http_error"
        message = "Not found." if exc.status_code == 404 else str(exc.detail)
        return JSONResponse(_body(code, message), status_code=exc.status_code)

    @app.exception_handler(NoFreeConnection)
    async def _busy(_: Request, exc: NoFreeConnection) -> JSONResponse:
        # Every database connection stayed in use for as long as a request waits for one.
        log.warning("No database connection was free: %s", exc)
        body = _body("busy", "ZoiQuest is busy at the moment. Try again in a few seconds.")
        return JSONResponse(body, status_code=503, headers={"Retry-After": "5"})

    # Unexpected errors are turned into this shape by RequestIdMiddleware, which keeps the request ID.
