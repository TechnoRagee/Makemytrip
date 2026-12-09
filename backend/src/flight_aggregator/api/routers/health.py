"""
Health checks and operational metrics endpoints.
"""

import time
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from flight_aggregator.core.config import settings
from flight_aggregator.core.database import get_db_session
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import create_access_token
from flight_aggregator.api.dependencies import require_admin_role
from flight_aggregator.cache import get_cache

router = APIRouter(tags=["Health & Monitoring"])


@router.get("/health", summary="Service Health Check")
async def health_check(session: AsyncSession = Depends(get_db_session)):
    start = time.time()
    
    # 1. DB Check
    db_healthy = False
    try:
        await session.execute(text("SELECT 1"))
        db_healthy = True
    except Exception as e:
        logger.warning(f"Health check DB probe failed: {e}")

    # 2. Cache Check
    cache = await get_cache()
    cache_healthy = await cache.health_check()

    duration_ms = int((time.time() - start) * 1000)
    overall_healthy = db_healthy and cache_healthy

    return {
        "status": "healthy" if overall_healthy else "degraded",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "latency_ms": duration_ms,
        "components": {
            "database": "connected" if db_healthy else "disconnected",
            "cache": "connected" if cache_healthy else "disconnected",
            "database_engine": "MySQL",
            "cache_backend": type(cache).__name__,
        },
        "version": settings.APP_VERSION,
    }


@router.get("/metrics", summary="Operational Metrics")
async def metrics(admin_user: dict = Depends(require_admin_role("superadmin", "admin"))):
    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "rate_limiting": {
            "enabled": settings.RATE_LIMIT_ENABLED,
            "limit_per_minute": settings.RATE_LIMIT_PER_MINUTE,
        },
        "cache": {
            "ttl_seconds": settings.CACHE_TTL_SECONDS,
        },
        "worker": {
            "concurrency": settings.WORKER_CONCURRENCY,
            "timeout_seconds": settings.COLLECTION_TIMEOUT_SECONDS,
            "default_source": settings.DEFAULT_SOURCE,
        },
    }


@router.post("/api/v1/public-token", summary="Issue Short-Lived Public Search Token")
async def issue_public_search_token(request: Request):
    """Issue a short-lived non-admin JWT for browser search UIs so no static API key is shipped in JS."""
    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").lower().strip()
    if sec_fetch_site == "cross-site":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-site token requests are not permitted.",
        )
    ttl_minutes = 15
    token = create_access_token(
        data={"sub": "web_client", "scope": "public_search"},
        expires_delta=timedelta(minutes=ttl_minutes),
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": ttl_minutes * 60,
    }
