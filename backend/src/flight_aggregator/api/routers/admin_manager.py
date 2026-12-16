"""
FastAPI Router for Universal Admin Management, CRUD Operations,
and Multi-format File Import / Export (Excel, CSV, DOCX, JSON).
"""

from typing import Optional, List, Dict, Any, NoReturn
import os
import pymysql
from fastapi import APIRouter, Depends, Query, HTTPException, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from flight_aggregator.cache import cached_query, get_cache
from flight_aggregator.cache.sections import CACHE_SECTIONS, TABLE_SECTIONS, TTL_ADMIN_COUNT
from flight_aggregator.core.config import settings
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import (
    sanitize_download_filename,
    validate_uploaded_file_content,
)
from flight_aggregator.api.dependencies import require_admin_user, require_admin_role
from flight_aggregator.services.admin_service import AdminService
from flight_aggregator.services.audit_service import AuditService


async def _invalidate_table_caches(table_key: str) -> None:
    """Clear relevant cached read responses after Admin writes."""
    section = TABLE_SECTIONS.get(table_key)
    if not section:
        return
    try:
        cache = await get_cache()
        for pattern in CACHE_SECTIONS[section]:
            await cache.delete_pattern(pattern)
    except Exception as exc:
        logger.warning(f"Failed to invalidate {section} cache after admin write: {exc}")

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB upload limit
ALLOWED_UPLOAD_EXTENSIONS = {".xlsx", ".xls", ".csv", ".tsv", ".docx", ".json", ".txt"}
ALLOWED_IMPORT_MODES = {"preview", "append", "upsert", "replace"}

router = APIRouter(
    prefix="/api/v1/admin",
    tags=["Universal Admin Management"],
    dependencies=[Depends(require_admin_user)],
)


def _raise_admin_http_error(action: str, exc: Exception, *, value_status: int = 400) -> NoReturn:
    """Translate domain/DB exceptions into consistent HTTP status codes without leaking raw SQL in production."""
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, ValueError):
        msg = str(exc)
        if msg.startswith("Unknown table key:"):
            status_code = 404
        elif "Duplicate entry detected" in msg:
            status_code = 409
        else:
            status_code = value_status
        raise HTTPException(status_code=status_code, detail=msg)
    if isinstance(exc, pymysql.err.IntegrityError):
        raise HTTPException(
            status_code=409,
            detail="Operation violates a unique or foreign-key constraint (possible duplicate or referenced record).",
        )
    logger.error(f"Admin {action} failed: {exc}", exc_info=True)
    detail = f"{action} failed: {exc}" if settings.DEBUG else f"{action} failed due to a server error."
    raise HTTPException(status_code=500, detail=detail)


@router.get("/overview")
async def get_admin_overview():
    """Returns high-level statistics across all databases and tables."""
    return await run_in_threadpool(AdminService.get_overview_stats)


@router.get("/tables")
async def get_admin_tables():
    """Returns list of manageable tables with schema columns, icons, and primary keys."""
    tables = await run_in_threadpool(AdminService.get_table_metadata)
    return {
        "status": "success",
        "tables": tables,
    }


@router.get("/data/{table_key}")
async def get_table_data(
    table_key: str,
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(25, ge=5, le=200, description="Records per page"),
    search: Optional[str] = Query(None, description="Multi-column search term"),
    sort_by: Optional[str] = Query(None, description="Column name to sort by"),
    sort_order: str = Query("asc", pattern="^(asc|desc)$", description="Sort order"),
):
    """Retrieves paginated and filtered records for any table."""
    try:
        # Counting a large table takes longer than reading a page of it, so moving between pages of the
        # same search reuses the total. Edits clear it (see _invalidate_table_caches).
        total = await cached_query(
            f"admin_count:{TABLE_SECTIONS.get(table_key, 'other')}", TTL_ADMIN_COUNT,
            AdminService.count_records, table_key, (search or "").strip(),
        )
        return await run_in_threadpool(
            AdminService.get_records,
            table_key=table_key,
            page=page,
            limit=limit,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            total=total or 0,
        )
    except Exception as e:
        _raise_admin_http_error("Database query", e, value_status=404)


@router.get("/data/{table_key}/{record_id}")
async def get_single_record(table_key: str, record_id: str):
    """Retrieves a single record by primary key."""
    try:
        record = await run_in_threadpool(AdminService.get_record_by_id, table_key, record_id)
        if not record:
            raise HTTPException(status_code=404, detail=f"Record not found with ID {record_id}")
        return {"status": "success", "data": record}
    except Exception as e:
        _raise_admin_http_error("Get record", e, value_status=404)


@router.post("/data/{table_key}")
async def create_new_record(
    table_key: str,
    payload: Dict[str, Any],
    admin_user: Dict[str, Any] = Depends(require_admin_role("superadmin", "admin", "editor")),
):
    """Creates a new record in the specified table."""
    try:
        created = await run_in_threadpool(AdminService.create_record, table_key, payload)
        await _invalidate_table_caches(table_key)
        await run_in_threadpool(
            AuditService.log_event,
            action="CREATE",
            module="ADMIN_CRUD",
            event_category="ADMIN_ACTIVITY",
            outcome="SUCCESS",
            severity="MEDIUM",
            actor_id=admin_user.get("id"),
            actor_username=admin_user.get("username"),
            actor_role=admin_user.get("role"),
            resource_type=table_key,
            resource_id=str(created.get("id") or "") if isinstance(created, dict) else "",
            after_values=created if isinstance(created, dict) else payload,
        )
        return {"status": "success", "message": "Record created successfully", "data": created}
    except Exception as e:
        _raise_admin_http_error("Create record", e, value_status=400)


@router.put("/data/{table_key}/{record_id}")
async def update_existing_record(
    table_key: str,
    record_id: str,
    payload: Dict[str, Any],
    admin_user: Dict[str, Any] = Depends(require_admin_role("superadmin", "admin", "editor")),
):
    """Updates an existing record by primary key."""
    try:
        before = await run_in_threadpool(AdminService.get_record_by_id, table_key, record_id)
        updated = await run_in_threadpool(AdminService.update_record, table_key, record_id, payload)
        await _invalidate_table_caches(table_key)
        await run_in_threadpool(
            AuditService.log_event,
            action="UPDATE",
            module="ADMIN_CRUD",
            event_category="ADMIN_ACTIVITY",
            outcome="SUCCESS",
            severity="MEDIUM",
            actor_id=admin_user.get("id"),
            actor_username=admin_user.get("username"),
            actor_role=admin_user.get("role"),
            resource_type=table_key,
            resource_id=str(record_id),
            before_values=before,
            after_values=updated if isinstance(updated, dict) else payload,
        )
        return {"status": "success", "message": "Record updated successfully", "data": updated}
    except Exception as e:
        _raise_admin_http_error("Update record", e, value_status=400)


@router.delete("/data/{table_key}/{record_id}")
async def delete_single_record(
    table_key: str,
    record_id: str,
    admin_user: Dict[str, Any] = Depends(require_admin_role("superadmin", "admin")),
):
    """Deletes a single record by primary key."""
    try:
        before = await run_in_threadpool(AdminService.get_record_by_id, table_key, record_id)
        success = await run_in_threadpool(AdminService.delete_record, table_key, record_id)
        if not success:
            raise HTTPException(status_code=404, detail="Record not found or already deleted")
        await _invalidate_table_caches(table_key)
        await run_in_threadpool(
            AuditService.log_event,
            action="DELETE",
            module="ADMIN_CRUD",
            event_category="ADMIN_ACTIVITY",
            outcome="SUCCESS",
            severity="HIGH",
            actor_id=admin_user.get("id"),
            actor_username=admin_user.get("username"),
            actor_role=admin_user.get("role"),
            resource_type=table_key,
            resource_id=str(record_id),
            before_values=before,
        )
        return {"status": "success", "message": f"Record {record_id} deleted successfully"}
    except Exception as e:
        _raise_admin_http_error("Delete record", e, value_status=404)


@router.post("/data/{table_key}/bulk-delete")
async def bulk_delete_records(
    table_key: str,
    payload: Dict[str, List[Any]],
    admin_user: Dict[str, Any] = Depends(require_admin_role("superadmin", "admin")),
):
    """Bulk deletes multiple records given a list of IDs."""
    ids = payload.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="No IDs provided for deletion")
    try:
        deleted_count = await run_in_threadpool(AdminService.bulk_delete_records, table_key, ids)
        await _invalidate_table_caches(table_key)
        await run_in_threadpool(
            AuditService.log_event,
            action="BULK_DELETE",
            module="ADMIN_CRUD",
            event_category="ADMIN_ACTIVITY",
            outcome="SUCCESS",
            severity="HIGH",
            actor_id=admin_user.get("id"),
            actor_username=admin_user.get("username"),
            actor_role=admin_user.get("role"),
            resource_type=table_key,
            resource_id=f"{deleted_count}_records",
            metadata={"deleted_count": deleted_count, "requested_ids": ids[:50]},
        )
        return {"status": "success", "message": f"{deleted_count} records deleted successfully", "deleted": deleted_count}
    except Exception as e:
        _raise_admin_http_error("Bulk delete", e, value_status=400)


@router.post("/upload/{table_key}")
async def upload_and_import_file(
    table_key: str,
    file: UploadFile = File(...),
    mode: str = Form("append", description="'append', 'upsert', 'replace', or 'preview'"),
    admin_user: Dict[str, Any] = Depends(require_admin_role("superadmin", "admin", "editor")),
):
    """
    Universal File Importer:
    Parses Excel (.xlsx/.xls), CSV, TSV, Word Document (.docx), or JSON files,
    enforces size & extension checks, and commits to MySQL or returns preview.
    """
    clean_mode = (mode or "").lower().strip()
    if clean_mode not in ALLOWED_IMPORT_MODES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid import mode '{mode}'. Allowed: {', '.join(sorted(ALLOWED_IMPORT_MODES))}",
        )

    try:
        raw_name = os.path.basename(file.filename or "uploaded_data.xlsx")
        ext = os.path.splitext(raw_name.lower())[1]
        if ext not in ALLOWED_UPLOAD_EXTENSIONS:
            await run_in_threadpool(
                AuditService.log_event,
                action="UNSUPPORTED_UPLOAD_FORMAT",
                module="ADMIN_UPLOAD",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="HIGH",
                actor_id=admin_user.get("id"),
                actor_username=admin_user.get("username"),
                actor_role=admin_user.get("role"),
                resource_type=table_key,
                resource_id=raw_name,
                failure_reason=f"Blocked disallowed upload extension '{ext}'",
            )
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file format '{raw_name}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}",
            )

        content = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            await run_in_threadpool(
                AuditService.log_event,
                action="OVERSIZED_UPLOAD",
                module="ADMIN_UPLOAD",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="MEDIUM",
                actor_id=admin_user.get("id"),
                actor_username=admin_user.get("username"),
                actor_role=admin_user.get("role"),
                resource_type=table_key,
                resource_id=raw_name,
                metadata={"max_bytes": MAX_UPLOAD_BYTES},
                failure_reason="Uploaded file exceeds 25 MB limit",
            )
            raise HTTPException(status_code=413, detail="Uploaded file exceeds the 25 MB maximum size limit.")

        try:
            raw_name = validate_uploaded_file_content(raw_name, content)
        except ValueError as val_err:
            await run_in_threadpool(
                AuditService.log_event,
                action="MALICIOUS_OR_INVALID_UPLOAD",
                module="ADMIN_UPLOAD",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="HIGH",
                actor_id=admin_user.get("id"),
                actor_username=admin_user.get("username"),
                actor_role=admin_user.get("role"),
                resource_type=table_key,
                resource_id=raw_name,
                metadata={"size_bytes": len(content)},
                failure_reason=str(val_err)[:300],
            )
            raise HTTPException(status_code=400, detail=str(val_err))

        actor_role = str(admin_user.get("role") or "").lower()
        if clean_mode == "replace" and actor_role not in ("superadmin", "admin"):
            await run_in_threadpool(
                AuditService.log_event,
                action="FORBIDDEN_ACCESS",
                module="ADMIN_UPLOAD",
                event_category="SECURITY",
                outcome="BLOCKED",
                severity="HIGH",
                actor_id=admin_user.get("id"),
                actor_username=admin_user.get("username"),
                actor_role=actor_role.upper(),
                resource_type=table_key,
                resource_id=raw_name,
                metadata={"mode": clean_mode},
                failure_reason="Destructive replace import requires admin or superadmin role",
            )
            raise HTTPException(
                status_code=403,
                detail="Only admin or superadmin roles can execute destructive replace imports.",
            )
        res = await run_in_threadpool(
            AdminService.import_records,
            table_key=table_key,
            file_bytes=content,
            filename=raw_name,
            mode=clean_mode,
        )
        if clean_mode != "preview":
            await _invalidate_table_caches(table_key)
        await run_in_threadpool(
            AuditService.log_event,
            action=f"IMPORT_{clean_mode.upper()}",
            module="ADMIN_UPLOAD",
            event_category="ADMIN_ACTIVITY",
            outcome="SUCCESS",
            severity="HIGH" if clean_mode == "replace" else "MEDIUM",
            actor_id=admin_user.get("id"),
            actor_username=admin_user.get("username"),
            actor_role=admin_user.get("role"),
            resource_type=table_key,
            resource_id=raw_name,
            metadata={
                "mode": clean_mode,
                "size_bytes": len(content),
                "inserted": res.get("inserted") if isinstance(res, dict) else None,
                "updated": res.get("updated") if isinstance(res, dict) else None,
                "skipped_duplicates": res.get("skipped_duplicates") if isinstance(res, dict) else None,
                "total_rows": res.get("total_rows") if isinstance(res, dict) else None,
            },
        )
        return res
    except Exception as e:
        _raise_admin_http_error("Import", e, value_status=400)


@router.get("/export/{table_key}")
async def export_table_file(
    table_key: str,
    format: str = Query("xlsx", pattern="^(xlsx|csv|json)$", description="Export format"),
    search: Optional[str] = Query(None, description="Filter export by search query"),
    admin_user: Dict[str, Any] = Depends(require_admin_role("superadmin", "admin")),
):
    """Streams an export of table records as Excel (.xlsx), CSV (.csv), or JSON (.json)."""
    try:
        buf, filename, mime_type = await run_in_threadpool(
            AdminService.export_records, table_key, format_type=format, search=search
        )
        await run_in_threadpool(
            AuditService.log_event,
            action="EXPORT",
            module="ADMIN_EXPORT",
            event_category="ADMIN_ACTIVITY",
            outcome="SUCCESS",
            severity="MEDIUM",
            actor_id=admin_user.get("id"),
            actor_username=admin_user.get("username"),
            actor_role=admin_user.get("role"),
            resource_type=table_key,
            resource_id=filename,
            metadata={"format": format, "has_search_filter": bool(search and search.strip())},
        )
        safe_fn = sanitize_download_filename(filename, fallback=f"{table_key}_export.{format}")
        return StreamingResponse(
            buf,
            media_type=mime_type,
            headers={
                "Content-Disposition": f'attachment; filename="{safe_fn}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )
    except Exception as e:
        _raise_admin_http_error("Export", e, value_status=400)


@router.get("/template/{table_key}")
async def download_table_template(
    table_key: str,
    format: str = Query("xlsx", pattern="^(xlsx|csv)$", description="Template format"),
    admin_user: Dict[str, Any] = Depends(require_admin_user),
):
    """Generates and downloads a clean sample import template with column headers and 1 sample row."""
    try:
        buf, filename, mime_type = await run_in_threadpool(
            AdminService.generate_template, table_key, format_type=format
        )
        await run_in_threadpool(
            AuditService.log_event,
            action="TEMPLATE_DOWNLOAD",
            module="ADMIN_EXPORT",
            event_category="ADMIN_ACTIVITY",
            outcome="SUCCESS",
            severity="LOW",
            actor_id=admin_user.get("id"),
            actor_username=admin_user.get("username"),
            actor_role=admin_user.get("role"),
            resource_type=table_key,
            resource_id=filename,
            metadata={"format": format},
        )
        safe_fn = sanitize_download_filename(filename, fallback=f"{table_key}_template.{format}")
        return StreamingResponse(
            buf,
            media_type=mime_type,
            headers={
                "Content-Disposition": f'attachment; filename="{safe_fn}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )
    except Exception as e:
        _raise_admin_http_error("Generate template", e, value_status=400)
