"""
Structured logging module for Enterprise Flight Data Aggregator.
Provides console and JSON formatting with request correlation IDs,
CRLF log-injection protection, and inline secret redaction.
"""

import contextvars
import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any, Dict

from flight_aggregator.core.config import settings

# Context variables propagated across each HTTP request / worker lifecycle
request_context_var: contextvars.ContextVar[Dict[str, str]] = contextvars.ContextVar(
    "audit_request_context",
    default={"request_id": "", "source_ip": "unknown", "user_agent": ""},
)

_INLINE_SECRET_RE = re.compile(
    r"(?i)(\b(?:bearer\s+|api[_-]?key[=:]\s*|password[=:]\s*|secret[=:]\s*|token[=:]\s*))([^\s,;\"'&]+)"
)


def _sanitize_for_log(text: Any) -> str:
    if text is None:
        return ""
    cleaned = re.sub(r"[\r\n\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(text))
    return _INLINE_SECRET_RE.sub(r"\1[REDACTED]", cleaned)


class CorrelationAndRedactionFilter(logging.Filter):
    """Injects correlation_id into log records and scrubs CRLF / inline secrets."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = request_context_var.get()
        corr_id = ctx.get("request_id") or "-"
        if not getattr(record, "correlation_id", None):
            record.correlation_id = corr_id
        # Normalize message safely if args aren't already formatted
        if isinstance(record.msg, str) and record.args:
            try:
                formatted = record.msg % record.args
                record.msg = _sanitize_for_log(formatted)
                record.args = ()
            except Exception:
                record.msg = _sanitize_for_log(record.msg)
        elif isinstance(record.msg, str):
            record.msg = _sanitize_for_log(record.msg)
        return True


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as structured JSON for log processors."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "correlation_id": getattr(record, "correlation_id", "-"),
            "message": _sanitize_for_log(record.getMessage()),
            "module": record.module,
            "func": record.funcName,
            "line": record.lineno,
        }
        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry)


def setup_logging():
    """Initializes and configures the root logger."""
    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.addFilter(CorrelationAndRedactionFilter())

    if settings.DEBUG:
        formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] [%(name)s] [cid=%(correlation_id)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    else:
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-7s | %(name)s | cid=%(correlation_id)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    # Silence noisy loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


setup_logging()
logger = logging.getLogger("flight_aggregator")
