import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)


class APIError(HTTPException):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(status, {"code": code, "message": message}, headers)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if isinstance(exc, APIError):
            detail = exc.detail
        else:
            messages = {400: "Malformed request", 404: "Resource not found", 405: "Method not allowed"}
            detail = {"code": f"http_{exc.status_code}", "message": messages.get(exc.status_code, "Request failed")}
        return JSONResponse({"error": detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        fields = [{"location": ".".join(map(str, error["loc"])), "code": error["type"]}
                  for error in exc.errors()]
        return JSONResponse({"error": {"code": "validation_error", "message": "Check the submitted fields",
                                      "fields": fields}}, status_code=422)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        logger.error("Database operation failed", extra={"error_type": type(exc).__name__})
        return JSONResponse({"error": {"code": "database_error", "message": "Database operation failed"}},
                            status_code=503)

    @app.middleware("http")
    async def unexpected_error(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:
            logger.error("Unexpected application error", extra={"error_type": type(exc).__name__})
            return JSONResponse({"error": {"code": "internal_error", "message": "Unexpected application error"}},
                                status_code=500)

