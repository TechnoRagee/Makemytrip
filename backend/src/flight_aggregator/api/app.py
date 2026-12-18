"""
FastAPI application factory and lifecycle management.
"""

import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from flight_aggregator.cache import retry_pending_clears
from flight_aggregator.core.config import settings
from flight_aggregator.core.http_cache import apply_http_cache
from flight_aggregator.core.logging import logger
from flight_aggregator.core.database import init_db, close_db
from flight_aggregator.core.db_helper import dispose_sync_engine
from flight_aggregator.api.middleware.logging import RequestLoggingMiddleware
from flight_aggregator.api.middleware.rate_limit import RateLimitMiddleware
from flight_aggregator.api.routers import flights, metadata, fares, health, admin, admin_auth, admin_manager, admin_security, trains, buses, trips, intracity_buses, dtc_bus, flight_schedule, railway_timetable, hotels, sitemaps
from flight_aggregator.api.dependencies import try_get_admin_user_from_request
from flight_aggregator.services.auth_service import AuthService
from flight_aggregator.services.audit_service import AuditService
from flight_aggregator.services.password_reset_service import PasswordResetService
from flight_aggregator.services.refresher_service import FareRefresherService
from flight_aggregator.workers import get_job_queue


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Initialize Database Tables
    logger.info("Initializing enterprise flight aggregator service...")
    await init_db()
    # Ensure admin auth, reset token, & immutable audit_logs schemas (blocking pymysql -> worker thread)
    await run_in_threadpool(AuthService.ensure_admin_users_table)
    await run_in_threadpool(PasswordResetService.ensure_reset_tokens_table)
    await run_in_threadpool(AuthService.bootstrap_initial_admin_from_env)
    await run_in_threadpool(AuditService.ensure_audit_logs_table)
    if settings.is_weak_secret_key:
        logger.warning("Security Notice: Using weak or default SECRET_KEY. Set a strong >=32-char SECRET_KEY in .env.")
    if not settings.DEBUG and not settings.ADMIN_COOKIE_SECURE:
        logger.warning("Security Notice: ADMIN_COOKIE_SECURE is False with DEBUG=False; enable True behind HTTPS.")
    cache_retry = asyncio.create_task(retry_pending_clears())
    yield
    # Shutdown
    cache_retry.cancel()
    logger.info("Gracefully shutting down flight aggregator service.")
    FareRefresherService.stop_background_loop()
    await get_job_queue().shutdown()
    await close_db()
    dispose_sync_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Enterprise Flight Data Aggregation Platform with authorized collection, "
            "Pydantic v2 normalization pipeline, MySQL persistence (aiomysql/PyMySQL), "
            "Redis/In-Memory caching, and asynchronous workers."
        ),
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url="/redoc" if settings.DEBUG else None,
        openapi_url="/openapi.json" if settings.DEBUG else None,
        lifespan=lifespan,
    )

    # 1. CORS Middleware (avoid wildcard '*' combined with allow_credentials=True)
    cors_origins = [
        o.strip()
        for o in settings.CORS_ALLOW_ORIGINS.split(",")
        if o.strip() and o.strip() != "*"
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=bool(cors_origins),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    )

    @app.middleware("http")
    async def enforce_request_size_limit(request: Request, call_next):
        max_bytes = 26 * 1024 * 1024 if request.url.path.startswith("/api/v1/admin/upload/") else 1 * 1024 * 1024
        content_len = request.headers.get("content-length")
        if content_len:
            try:
                if int(content_len) > max_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={"error": "Payload Too Large", "detail": "Request body exceeds allowed size limit."},
                    )
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content={"error": "Invalid Content-Length", "detail": "Malformed Content-Length header."},
                )
        return await call_next(request)

    @app.middleware("http")
    async def add_security_and_cache_headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        is_admin_path = path.startswith(("/admin", "/api/v1/admin"))
        # Global baseline security headers across all routes
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Permissions-Policy", "geolocation=(self), microphone=(), camera=()")
        frame_anc = "'none'" if is_admin_path else "'self'"
        csp_value = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://unpkg.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://unpkg.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: https://*.tile.openstreetmap.org https://tile.openstreetmap.org https://unpkg.com; "
            "connect-src 'self' https://*.tile.openstreetmap.org; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            f"frame-ancestors {frame_anc}"
        )
        response.headers.setdefault("Content-Security-Policy", csp_value)
        if settings.ADMIN_COOKIE_SECURE or request.url.scheme == "https":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if is_admin_path:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "same-origin"
        else:
            response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            # Browser/CDN caching policy + ETag revalidation (see core/http_cache.py).
            # Previously every page and static file was sent no-store, so nothing was ever cached.
            response = await apply_http_cache(request, response)
        return response

    from starlette.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # 2. Rate Limiting Middleware
    app.add_middleware(RateLimitMiddleware)

    # 3. Request Logging & Correlation ID Middleware
    app.add_middleware(RequestLoggingMiddleware)

    # 4. Exception Handlers
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        from flight_aggregator.services.audit_service import get_request_context
        req_id = get_request_context().get("request_id") or ""
        logger.error(f"Unhandled server error on {request.method} {request.url.path}: {exc}", exc_info=True)
        await run_in_threadpool(
            AuditService.safe_log_event,
            action="UNHANDLED_SERVER_ERROR",
            module="API_GATEWAY",
            event_category="SECURITY",
            outcome="FAILURE",
            severity="HIGH",
            resource_type="HTTP_ENDPOINT",
            resource_id=request.url.path,
            metadata={"method": request.method, "exception_type": type(exc).__name__},
            failure_reason=str(exc)[:300],
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": "Internal Server Error",
                "detail": str(exc) if settings.DEBUG else "An unexpected internal error occurred.",
                "request_id": req_id,
            },
        )

    # 5. Include API Routers
    app.include_router(health.router)
    app.include_router(flights.router)
    app.include_router(trains.router)
    app.include_router(buses.router)
    app.include_router(trips.router)
    app.include_router(intracity_buses.router)
    app.include_router(dtc_bus.router)
    app.include_router(flight_schedule.router)
    app.include_router(railway_timetable.router)
    app.include_router(metadata.router)
    app.include_router(fares.router)
    app.include_router(admin.router)
    app.include_router(admin_auth.router)
    app.include_router(admin_manager.router)
    app.include_router(admin_security.router)
    app.include_router(hotels.router)
    app.include_router(sitemaps.router)

    # 6. Mount Frontend Web App
    from pathlib import Path
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import FileResponse
    try:
        frontend_dir = Path(__file__).resolve().parents[4] / "frontend"
        if frontend_dir.exists():
            if (frontend_dir / "assets").exists():
                app.mount("/assets", StaticFiles(directory=str(frontend_dir / "assets")), name="assets")
            if (frontend_dir / "css").exists():
                app.mount("/css", StaticFiles(directory=str(frontend_dir / "css")), name="css")
            if (frontend_dir / "js").exists():
                app.mount("/js", StaticFiles(directory=str(frontend_dir / "js")), name="js")

            @app.get("/admin/login", include_in_schema=False)
            @app.get("/admin/login.html", include_in_schema=False)
            @app.get("/admin-login.html", include_in_schema=False)
            async def serve_admin_login_page(request: Request):
                if await run_in_threadpool(try_get_admin_user_from_request, request):
                    return RedirectResponse(url="/admin", status_code=302)
                return FileResponse(str(frontend_dir / "admin-login.html"))

            @app.get("/admin/reset-password", include_in_schema=False)
            async def serve_admin_reset_password_page():
                # The same page; it shows the new-password form when the address carries a token after '#'
                return FileResponse(str(frontend_dir / "admin-login.html"))

            @app.get("/admin", include_in_schema=False)
            @app.get("/admin/", include_in_schema=False)
            @app.get("/admin.html", include_in_schema=False)
            @app.get("/admin/dashboard", include_in_schema=False)
            async def serve_admin_page(request: Request):
                if not await run_in_threadpool(try_get_admin_user_from_request, request):
                    return RedirectResponse(url="/admin/login", status_code=302)
                return FileResponse(str(frontend_dir / "admin.html"))

            @app.get("/", include_in_schema=False)
            @app.get("/index.html", include_in_schema=False)
            async def serve_home():
                return RedirectResponse(url="/flight-schedule/", status_code=301)

            @app.get("/flights.html", include_in_schema=False)
            async def serve_flights_page():
                return RedirectResponse(url="/flight-schedule/", status_code=301)

            @app.get("/flight-search.html", include_in_schema=False)
            @app.get("/flight-search", include_in_schema=False)
            async def serve_flight_search_page():
                return RedirectResponse(url="/flight-schedule/", status_code=301)

            @app.get("/flight_schedule", include_in_schema=False)
            @app.get("/flight_schedule/", include_in_schema=False)
            @app.get("/flight schedule", include_in_schema=False)
            @app.get("/flight schedule/", include_in_schema=False)
            async def serve_flight_schedule_underscore_index():
                return RedirectResponse(url="/flight-schedule/", status_code=301)

            @app.get("/flight_schedule/{full_path:path}", include_in_schema=False)
            @app.get("/flight schedule/{full_path:path}", include_in_schema=False)
            async def serve_flight_schedule_underscore_path(full_path: str):
                cleaned_path = full_path.replace(" ", "-")
                return RedirectResponse(url=f"/flight-schedule/{cleaned_path}", status_code=301)

            @app.get("/railway_timetable", include_in_schema=False)
            @app.get("/railway_timetable/", include_in_schema=False)
            @app.get("/railway timetable", include_in_schema=False)
            @app.get("/railway timetable/", include_in_schema=False)
            async def serve_railway_timetable_alt_index():
                return RedirectResponse(url="/railway-timetable/", status_code=301)

            @app.get("/railway_timetable/{full_path:path}", include_in_schema=False)
            @app.get("/railway timetable/{full_path:path}", include_in_schema=False)
            async def serve_railway_timetable_alt_path(full_path: str):
                cleaned_path = full_path.replace(" ", "-")
                return RedirectResponse(url=f"/railway-timetable/{cleaned_path}", status_code=301)

            @app.get("/trains.html", include_in_schema=False)
            async def serve_trains_page():
                return RedirectResponse(url="/railway-timetable/", status_code=301)

            @app.get("/buses.html", include_in_schema=False)
            async def serve_buses_page():
                return FileResponse(str(frontend_dir / "buses.html"))

            @app.get("/favicon.ico", include_in_schema=False)
            async def serve_favicon():
                return FileResponse(str(frontend_dir / "assets" / "M 50 x 50.png"), media_type="image/png")

            @app.get("/favicon.png", include_in_schema=False)
            async def serve_favicon_png():
                return FileResponse(str(frontend_dir / "assets" / "M 50 x 50.png"), media_type="image/png")

            @app.get("/logo.png", include_in_schema=False)
            async def serve_logo_root():
                return FileResponse(str(frontend_dir / "assets" / "Logo.png"), media_type="image/png")

            if (frontend_dir / "data").exists():
                app.mount("/data", StaticFiles(directory=str(frontend_dir / "data")), name="data")

            railway_img_dir = Path(__file__).resolve().parents[4] / "railway-timetable" / "img"
            if railway_img_dir.exists():
                app.mount("/railway-timetable/img", StaticFiles(directory=str(railway_img_dir)), name="railway_timetable_img")
                app.mount("/img", StaticFiles(directory=str(railway_img_dir)), name="img")

            @app.get("/city-buses.html", include_in_schema=False)
            @app.get("/city-buses", include_in_schema=False)
            @app.get("/city buses.html", include_in_schema=False)
            @app.get("/city buses", include_in_schema=False)
            @app.get("/intracity-buses.html", include_in_schema=False)
            @app.get("/intracity-buses", include_in_schema=False)
            async def serve_city_buses_page():
                return FileResponse(str(frontend_dir / "city-buses.html"))

            @app.get("/hotels.html", include_in_schema=False)
            @app.get("/hotels", include_in_schema=False)
            @app.get("/hotel-booking", include_in_schema=False)
            async def serve_hotels_page():
                return FileResponse(str(frontend_dir / "hotels.html"))

            @app.get("/hotels/{state_slug}/{city_slug}/{hotel_id}", include_in_schema=False)
            @app.get("/hotels/{state_slug}/{city_slug}/{hotel_id}.html", include_in_schema=False)
            @app.get("/hotel/{hotel_id}", include_in_schema=False)
            @app.get("/hotel/{hotel_id}.html", include_in_schema=False)
            async def serve_hotel_detail_page(hotel_id: str, state_slug: str = None, city_slug: str = None):
                from starlette.responses import RedirectResponse
                from urllib.parse import unquote
                clean_id = unquote(hotel_id).replace(".html", "").strip()
                s_clean = unquote(state_slug).strip().lower() if state_slug else ""
                c_clean = unquote(city_slug).strip().lower().replace(" ", "-") if city_slug else ""

                # If numeric ID, or legacy /hotel/ route, or city has spaces or alias
                is_numeric = clean_id.isdigit()
                needs_canonical_check = is_numeric or not state_slug or not city_slug or (" " in hotel_id) or (city_slug and (" " in city_slug or "%20" in city_slug))
                if needs_canonical_check:
                    def _lookup_canonical_hotel_url():
                        # Blocking pymysql lookup: runs in a worker thread, not on the event loop.
                        from flight_aggregator.services.admin_service import get_db_connection
                        with get_db_connection("flight_aggregator") as conn:
                            cur = conn.cursor()
                            if is_numeric:
                                cur.execute("SELECT slug, stateslug, cityslug FROM hotels WHERE id = ? LIMIT 1", (int(clean_id),))
                            else:
                                cur.execute("SELECT slug, stateslug, cityslug FROM hotels WHERE slug = ? OR id = ? LIMIT 1", (clean_id, 0))
                            row = cur.fetchone()
                        if row:
                            h_slug = row.get("slug") if isinstance(row, dict) else row[0]
                            h_state = row.get("stateslug") if isinstance(row, dict) else row[1]
                            h_city = row.get("cityslug") if isinstance(row, dict) else row[2]
                            if h_slug and h_state and h_city:
                                return f"/hotels/{h_state}/{h_city}/{h_slug}"
                        return None

                    try:
                        canonical_url = await run_in_threadpool(_lookup_canonical_hotel_url)
                        if canonical_url:
                            return RedirectResponse(url=canonical_url, status_code=301)
                    except Exception as err:
                        logger.warning(f"Error checking hotel canonical redirect: {err}")

                return FileResponse(str(frontend_dir / "hotel-detail.html"))

            @app.get("/hotels/{state_slug}/{city_slug}", include_in_schema=False)
            @app.get("/hotels-india/{state_slug}/{city_slug}.html", include_in_schema=False)
            async def serve_hotel_city_page(request: Request, state_slug: str, city_slug: str):
                from starlette.responses import RedirectResponse
                from urllib.parse import unquote
                s_clean = unquote(state_slug).lower().strip()
                c_clean = unquote(city_slug).lower().strip().replace(".html", "")
                if s_clean in ("null", "undefined", "") or c_clean in ("null", "undefined", ""):
                    return RedirectResponse(url="/hotels.html", status_code=302)

                is_hotels_india = request.url.path.startswith("/hotels-india/")
                try:
                    from flight_aggregator.api.routers.hotels import CITY_SLUG_ALIASES, STATE_SLUG_ALIASES
                    s_clean_hyphen = s_clean.replace(" ", "-")
                    resolved_s = STATE_SLUG_ALIASES.get(s_clean_hyphen, s_clean_hyphen)
                    c_clean_hyphen = c_clean.replace(" ", "-")
                    resolved_c = CITY_SLUG_ALIASES.get(c_clean_hyphen, c_clean_hyphen)
                    if is_hotels_india:
                        s_legacy = resolved_s.replace("-", "")
                        c_legacy = resolved_c.replace("-", "")
                        if s_clean != s_legacy or c_clean != c_legacy:
                            return RedirectResponse(url=f"/hotels-india/{s_legacy}/{c_legacy}.html", status_code=301)
                    elif state_slug != resolved_s or city_slug != resolved_c:
                        return RedirectResponse(url=f"/hotels/{resolved_s}/{resolved_c}", status_code=301)
                except Exception as alias_err:
                    logger.warning(f"City slug alias canonicalization error for '{city_slug}': {alias_err}")

                return FileResponse(str(frontend_dir / "hotel-city.html"))

            @app.get("/hotels/{state_slug}", include_in_schema=False)
            @app.get("/hotels-india/{state_slug}", include_in_schema=False)
            @app.get("/hotels-india/{state_slug}/", include_in_schema=False)
            async def serve_hotel_state_page(request: Request, state_slug: str):
                from starlette.responses import RedirectResponse
                s_clean = state_slug.lower().strip().replace(" ", "-")
                if s_clean in ("null", "undefined", ""):
                    return RedirectResponse(url="/hotels.html", status_code=302)
                is_hotels_india = request.url.path.startswith("/hotels-india/")
                try:
                    from flight_aggregator.api.routers.hotels import STATE_SLUG_ALIASES
                    resolved_s = STATE_SLUG_ALIASES.get(s_clean, s_clean)
                    if is_hotels_india:
                        s_legacy = resolved_s.replace("-", "")
                        if s_clean != s_legacy:
                            return RedirectResponse(url=f"/hotels-india/{s_legacy}", status_code=301)
                    elif state_slug != resolved_s:
                        return RedirectResponse(url=f"/hotels/{resolved_s}", status_code=301)
                except Exception:
                    resolved_s = s_clean
                if resolved_s in ("delhi", "goa"):
                    return FileResponse(str(frontend_dir / "hotel-city.html"))
                return FileResponse(str(frontend_dir / "hotel-state.html"))
    except Exception as e:
        logger.warning(f"Could not mount frontend static directory: {e}")

    return app


app = create_app()
