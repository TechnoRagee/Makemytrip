"""
Read-only Security Monitoring & Immutable Audit Logs API Router (Admin-only).
Supports summary KPIs, 7-day trends, hash-chain verification, filtered search, and CSV/JSON export.
Audit records cannot be edited or deleted via any endpoint.
"""

import csv
import io
import json
from datetime import datetime, timezone
from typing import Dict, Any, Optional
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from flight_aggregator.api.dependencies import require_admin_role
from flight_aggregator.core.security import neutralize_spreadsheet_cell, sanitize_download_filename
from flight_aggregator.services.audit_service import AuditService

router = APIRouter(
    prefix="/api/v1/admin/security",
    tags=["Security Monitoring & Audit Logs"],
    dependencies=[Depends(require_admin_role("superadmin", "admin"))],
)


def _neutralize_csv_cell(val: Any) -> str:
    if val is None:
        return ""
    return str(neutralize_spreadsheet_cell(str(val)))


@router.get("/summary")
async def get_security_summary():
    """Return security event totals, login breakdown, alerts, trends, and hash-chain integrity."""
    summary = await run_in_threadpool(AuditService.get_security_summary)
    return {
        "status": "success",
        "data": summary,
    }


@router.get("/logs")
async def list_audit_logs(
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=5, le=200),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    actor: Optional[str] = Query(None),
    role: Optional[str] = Query(None),
    module: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    outcome: Optional[str] = Query(None),
    resource_id: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
):
    """Read-only search and filter over immutable audit_logs."""
    res = await run_in_threadpool(
        AuditService.query_logs,
        page=page,
        limit=limit,
        date_from=date_from,
        date_to=date_to,
        actor=actor,
        role=role,
        module=module,
        action=action,
        category=category,
        severity=severity,
        outcome=outcome,
        resource_id=resource_id,
        search=search,
    )
    return {"status": "success", **res}


@router.get("/export")
async def export_audit_logs(
    format: str = Query("csv", pattern="^(csv|json)$"),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    actor: Optional[str] = Query(None),
    role: Optional[str] = Query(None),
    module: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    outcome: Optional[str] = Query(None),
    resource_id: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    admin_user: Dict[str, Any] = Depends(require_admin_role("superadmin", "admin")),
):
    """Securely export filtered audit reports (CSV with formula neutralization, or JSON)."""
    res = await run_in_threadpool(
        AuditService.query_logs,
        page=1,
        limit=200,
        date_from=date_from,
        date_to=date_to,
        actor=actor,
        role=role,
        module=module,
        category=category,
        severity=severity,
        outcome=outcome,
        resource_id=resource_id,
        search=search,
    )
    logs = res["logs"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")

    await run_in_threadpool(
        AuditService.log_event,
        action="AUDIT_REPORT_EXPORTED",
        module="SECURITY_DASHBOARD",
        event_category="ADMIN_ACTIVITY",
        outcome="SUCCESS",
        severity="MEDIUM",
        actor_id=admin_user.get("id"),
        actor_username=admin_user.get("username"),
        actor_role=admin_user.get("role"),
        resource_type="AUDIT_LOGS",
        resource_id=f"audit_report_{stamp}.{format}",
        metadata={"format": format, "exported_count": len(logs)},
    )

    if format == "json":
        buf = io.BytesIO(json.dumps(logs, indent=2, default=str).encode("utf-8"))
        safe_fn = sanitize_download_filename(f"audit_report_{stamp}.json", "audit_report.json")
        return StreamingResponse(
            buf,
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_fn}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    cols = [
        "event_id", "timestamp", "actor_username", "actor_role", "action",
        "module", "event_category", "severity", "outcome", "resource_type",
        "resource_id", "source_ip", "request_id", "failure_reason", "record_hash",
    ]
    text_buf = io.StringIO()
    writer = csv.writer(text_buf)
    writer.writerow(cols)
    for row in logs:
        writer.writerow([_neutralize_csv_cell(row.get(c)) for c in cols])

    byte_buf = io.BytesIO(text_buf.getvalue().encode("utf-8-sig"))
    safe_csv_fn = sanitize_download_filename(f"audit_report_{stamp}.csv", "audit_report.csv")
    return StreamingResponse(
        byte_buf,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_csv_fn}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
