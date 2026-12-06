"""Centralized exceptions and FastAPI error handlers."""

import logging
import re
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.core.config import get_settings
from app.core.logging import correlation_id_var

logger = logging.getLogger(__name__)
_DEV_ORIGIN_RE = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")


def _cors_headers_for_request(request: Request) -> dict[str, str]:
    """Attach CORS headers on exception responses (e.g. 500s caught outside CORSMiddleware)."""
    origin = request.headers.get("origin")
    if not origin:
        return {}
    settings = get_settings()
    regex_match = bool(
        settings.CORS_ORIGIN_REGEX and re.match(settings.CORS_ORIGIN_REGEX, origin)
    ) or (settings.APP_ENV == "development" and bool(_DEV_ORIGIN_RE.match(origin)))
    allowed = origin in settings.cors_origins_list or regex_match
    if not allowed:
        return {}
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Credentials": "true",
        "Vary": "Origin",
    }


class SentinelError(Exception):
    """Base domain exception for Project Sentinel."""

    def __init__(self, message: str, status_code: int = 400, code: str = "sentinel_error"):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class PolicyViolationError(SentinelError):
    """Raised when a deterministic safety policy blocks an action."""

    def __init__(self, message: str, code: str = "policy_violation"):
        super().__init__(message=message, status_code=403, code=code)


class ProviderUnavailableError(SentinelError):
    """Raised when an external LLM or memory provider is unavailable."""

    def __init__(self, message: str):
        super().__init__(message=message, status_code=503, code="provider_unavailable")


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers on the FastAPI app."""

    @app.exception_handler(SentinelError)
    async def handle_sentinel_error(request: Request, exc: SentinelError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.code,
                "detail": exc.message,
                "correlation_id": correlation_id_var.get("-"),
            },
            headers=_cors_headers_for_request(request),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": "http_error",
                "detail": exc.detail,
                "correlation_id": correlation_id_var.get("-"),
            },
            headers=_cors_headers_for_request(request),
        )

    @app.exception_handler(OperationalError)
    async def handle_db_operational_error(request: Request, exc: OperationalError) -> JSONResponse:
        logger.warning("Database operational error: %s", exc)
        return JSONResponse(
            status_code=503,
            content={
                "error": "database_unavailable",
                "detail": "Sentinel PostgreSQL database is unreachable or busy. Ensure the 'postgres' container is running.",
                "correlation_id": correlation_id_var.get("-"),
            },
            headers=_cors_headers_for_request(request),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, (ConnectionError, OSError, SQLAlchemyError)) and "postgres" in str(exc).lower():
            return JSONResponse(
                status_code=503,
                content={
                    "error": "database_unavailable",
                    "detail": "Sentinel PostgreSQL database is unreachable. Ensure the 'postgres' container is running.",
                    "correlation_id": correlation_id_var.get("-"),
                },
                headers=_cors_headers_for_request(request),
            )
        logger.exception("Unhandled backend error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "error": "internal_server_error",
                "detail": "An unexpected internal error occurred.",
                "correlation_id": correlation_id_var.get("-"),
            },
            headers=_cors_headers_for_request(request),
        )
