"""Structured JSON logging with correlation ID propagation and secret redaction."""

import contextvars
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="-")

_SECRET_PATTERNS = [
    re.compile(r"(gsk_[A-Za-z0-9_-]{10,})"),
    re.compile(r"(sk-or-v1-[A-Za-z0-9_-]{10,})"),
    re.compile(r"(hsk_[A-Za-z0-9_-]{10,})"),
    re.compile(r"(hs_[A-Za-z0-9_-]{10,})"),
    re.compile(r"(Bearer\s+[A-Za-z0-9._-]{12,})", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    """Mask known API token patterns in log strings."""
    result = text
    for pattern in _SECRET_PATTERNS:
        result = pattern.sub("[REDACTED]", result)
    return result


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "correlation_id": correlation_id_var.get("-"),
            "message": redact_secrets(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger for structured JSON output."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root.handlers.clear()
    root.addHandler(handler)
    # Prevent periodic background polling from flooding stdout with per-request httpx logs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
