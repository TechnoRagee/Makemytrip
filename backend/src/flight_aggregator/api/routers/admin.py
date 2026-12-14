"""
Administrative endpoints: Fare Refresher management and manual triggers.
"""

from typing import Optional
from fastapi import APIRouter, Depends, Query, BackgroundTasks
from starlette.concurrency import run_in_threadpool
from flight_aggregator.api.dependencies import require_admin_role
from flight_aggregator.core.config import settings
from flight_aggregator.services.audit_service import AuditService
from flight_aggregator.services.refresher_service import FareRefresherService

router = APIRouter(prefix="/admin", tags=["Admin & Scheduler"])


@router.get("/scheduler-status", summary="Get Fare Refresher Status")
async def get_scheduler_status(admin_user: dict = Depends(require_admin_role("superadmin", "admin"))):
    """Returns real-time status of the fare refresher service (admin-only)."""
    return await FareRefresherService.get_scheduler_status()


@router.post("/refresh-fares", summary="Trigger Immediate Fare Refresh")
async def trigger_refresh(
    background_tasks: BackgroundTasks,
    days_ahead: Optional[int] = Query(None, ge=1, le=14, description="Days ahead to refresh"),
    run_in_background: bool = Query(True, description="Run as background task or wait for completion"),
    admin_user: dict = Depends(require_admin_role("superadmin", "admin")),
):
    """
    Manually triggers an immediate fare refresh cycle across top routes (admin-only).
    """
    await run_in_threadpool(
        AuditService.log_event,
        action="FARE_REFRESH_TRIGGERED",
        module="SCHEDULER",
        event_category="ADMIN_ACTIVITY",
        outcome="SUCCESS",
        severity="MEDIUM",
        actor_id=admin_user.get("id"),
        actor_username=admin_user.get("username"),
        actor_role=admin_user.get("role"),
        resource_type="SCHEDULER_JOB",
        resource_id="refresh_all_routes",
        metadata={"days_ahead": days_ahead, "run_in_background": run_in_background},
    )
    if not settings.MOCK_DATA_ENABLED:
        # No real fare source is configured; refreshing would only write generated fares.
        return {"status": "skipped", "message": "No real fare source is configured; generated fares are disabled."}
    if run_in_background:
        background_tasks.add_task(FareRefresherService.refresh_all_routes, days_ahead)
        return {
            "status": "triggered",
            "message": "Fare refresh cycle dispatched in the background. Check /admin/scheduler-status for progress.",
        }
    else:
        stats = await FareRefresherService.refresh_all_routes(days_ahead)
        return {"status": "completed", "stats": stats}
