"""Unified domain errors and a single {code, message} error format.

Every failure in the system carries a machine-readable ``code`` plus a
human-readable ``message`` so that both the REST layer and the AI/MCP layer can
present problems consistently (TZ §5.2).
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code

    def as_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


# Reusable factories -----------------------------------------------------------
def not_found(entity: str = "Resource") -> AppError:
    return AppError("not_found", f"{entity} not found.", 404)


def forbidden(message: str = "You are not allowed to perform this action.") -> AppError:
    return AppError("forbidden", message, 403)


def unauthorized(message: str = "Authentication required.") -> AppError:
    return AppError("unauthorized", message, 401)


def conflict(code: str, message: str) -> AppError:
    return AppError(code, message, 409)


def invalid(message: str, code: str = "invalid_request") -> AppError:
    return AppError(code, message, 400)


def slot_taken() -> AppError:
    return conflict("slot_taken", "That time slot is already booked.")


def register_error_handlers(app: FastAPI) -> None:
    """Attach handlers so every error uses the same envelope."""

    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.as_dict())

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {401: "unauthorized", 403: "forbidden", 404: "not_found"}.get(
            exc.status_code, "http_error"
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": str(exc.detail)}},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed.",
                    "details": jsonable_encoder(exc.errors()),
                }
            },
        )
