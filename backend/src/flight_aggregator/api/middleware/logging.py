"""
Request timing, safe Correlation ID sanitization, and audit request-context middleware.
"""

import re
import time
import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import resolve_client_ip
from flight_aggregator.services.audit_service import set_request_context, reset_request_context

_VALID_CORR_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        raw_corr = (request.headers.get("X-Correlation-ID") or "").strip()
        corr_id = raw_corr if _VALID_CORR_RE.match(raw_corr) else str(uuid.uuid4())
        source_ip = resolve_client_ip(request)
        user_agent = request.headers.get("User-Agent", "")
        token = set_request_context(corr_id, source_ip, user_agent)

        start_time = time.time()
        try:
            response = await call_next(request)
        finally:
            reset_request_context(token)

        duration_ms = int((time.time() - start_time) * 1000)
        response.headers["X-Correlation-ID"] = corr_id
        response.headers["X-Response-Time-Ms"] = str(duration_ms)

        if not request.url.path.startswith(("/docs", "/openapi.json")):
            logger.info(
                f"{request.method} {request.url.path} -> {response.status_code} ({duration_ms}ms)"
            )

        return response
