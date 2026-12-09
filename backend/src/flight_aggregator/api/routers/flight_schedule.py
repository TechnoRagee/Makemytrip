"""
FastAPI Router for Indian Domestic Flight Schedules & SEO SSR Pages:
- Server-Side Rendered (SSR) HTML pages with 100% SEO parity:
  - /flight-schedule/ & /flight-schedule/index.html
  - /flight-schedule/{source}-{destination}.html
  - /flight-schedule/{source}-flight-schedule.html
  - /flight-schedule/flights-to-{destination}.html
  - /flight-schedule/flight-schedule-sitemap.xml
- Interactive JSON APIs for live autocomplete and client-side schedule lookups.
"""

import html
import re
from pathlib import Path
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Request, Query, HTTPException, Response, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from flight_aggregator.api.dependencies import require_admin_role
from flight_aggregator.services.audit_service import AuditService
from flight_aggregator.services.flight_schedule_service import FlightScheduleService

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(tags=["Flight Schedule SSR & SEO"])


# ==========================================
# 1. SSR HTML ENDPOINTS
# ==========================================

@router.get("/flight-schedule/", response_class=HTMLResponse)
@router.get("/flight-schedule/index.html", response_class=HTMLResponse)
async def flight_schedule_index(request: Request):
    """Master Flight Schedule directory listing popular routes and all airports."""
    popular = await run_in_threadpool(FlightScheduleService.get_popular_routes, limit=40)
    airports = await run_in_threadpool(FlightScheduleService.get_all_airports)

    return templates.TemplateResponse(
        request=request,
        name="flight_schedule/index.html",
        context={
            "popular_routes": popular,
            "airports": airports,
        }
    )


@router.get("/flight-schedule/{source}-flight-schedule.html", response_class=HTMLResponse)
async def flights_from_city_page(request: Request, source: str):
    """SSR page for all direct flight departures from a source city."""
    data = await run_in_threadpool(FlightScheduleService.get_flights_from_city, source)
    if not data:
        popular = await run_in_threadpool(FlightScheduleService.get_popular_routes, limit=10)
        return templates.TemplateResponse(
            request=request,
            name="flight_schedule/404.html",
            context={
                "popular_routes": popular,
                "invalid_route": f"Flights from {source.title()}"
            },
            status_code=404
        )

    # 301 Redirect alias to canonical (e.g. bangalore -> bengaluru)
    if source != data["source_slug"]:
        return RedirectResponse(url=f"/flight-schedule/{data['source_slug']}-flight-schedule.html", status_code=301)

    return templates.TemplateResponse(
        request=request,
        name="flight_schedule/city_flights.html",
        context={
            "city": data["city"],
            "city_slug": data["source_slug"],
            "airport": data["airport"],
            "route_list": data["destinations"],
            "total_connected_cities": data["total_destinations"],
            "total_flights": data["total_flights"],
            "is_outbound": True,
        }
    )


@router.get("/flight-schedule/flights-to-{destination}.html", response_class=HTMLResponse)
async def flights_to_city_page(request: Request, destination: str):
    """SSR page for all direct flight arrivals landing at a destination city (Template B)."""
    data = await run_in_threadpool(FlightScheduleService.get_flights_to_city, destination)
    if not data:
        popular = await run_in_threadpool(FlightScheduleService.get_popular_routes, limit=10)
        return templates.TemplateResponse(
            request=request,
            name="flight_schedule/404.html",
            context={
                "popular_routes": popular,
                "invalid_route": f"Flights to {destination.title()}"
            },
            status_code=404
        )

    # 301 Redirect alias to canonical (e.g. bangalore -> bengaluru)
    if destination != data["destination_slug"]:
        return RedirectResponse(url=f"/flight-schedule/flights-to-{data['destination_slug']}.html", status_code=301)

    page_url = f"https://www.mapsofindia.com/flight-schedule/flights-to-{data['destination_slug']}.html"
    seo_data = FlightScheduleService.generate_destination_hub_seo_data(
        data["airport"],
        data["origins"],
        page_url
    )

    return templates.TemplateResponse(
        request=request,
        name="flight_schedule/city_flights.html",
        context={
            "city": data["city"],
            "city_slug": data["destination_slug"],
            "airport": data["airport"],
            "route_list": data["origins"],
            "total_connected_cities": data["total_origins"],
            "total_flights": data["total_flights"],
            "is_outbound": False,
            "page_url": page_url,
            "seo_title": seo_data["seo_title"],
            "meta_description": seo_data["meta_description"],
            "h1_title": seo_data["h1_title"],
            "intro_text": seo_data["intro_text"],
            "faq_items": seo_data["faq_items"],
            "schema_json": seo_data["schema_json"],
        }
    )


@router.get("/flight-schedule/{route_slug}.html", response_class=HTMLResponse)
async def city_pair_flight_schedule_page(
    request: Request,
    route_slug: str,
    stops: Optional[str] = Query(None)
):
    """
    SSR page for a city-pair flight corridor (e.g. /flight-schedule/delhi-mumbai.html).
    Parses origin and destination from slug with stops filtering (?stops=nonstop / ?stops=withstop).
    """
    if route_slug in ("index", "flight-schedule"):
        return await flight_schedule_index(request)

    import re
    # Normalize slug: convert spaces, underscores, + to hyphens
    normalized_slug = re.sub(r'[\s_+]+', '-', route_slug.strip()).lower()
    if normalized_slug != route_slug:
        q_str = f"?stops={stops}" if stops else ""
        return RedirectResponse(url=f"/flight-schedule/{normalized_slug}.html{q_str}", status_code=301)

    # Split slug by '-'
    parts = normalized_slug.split("-")
    if len(parts) < 2:
        popular = await run_in_threadpool(FlightScheduleService.get_popular_routes, limit=10)
        return templates.TemplateResponse(
            request=request,
            name="flight_schedule/404.html",
            context={
                "popular_routes": popular,
                "invalid_route": route_slug.replace("-", " ").title()
            },
            status_code=404
        )

    def _resolve_route_sync():
        for i in range(1, len(parts)):
            src = "-".join(parts[:i])
            dest = "-".join(parts[i:])
            res = FlightScheduleService.get_route_schedule(src, dest)
            if res:
                return res
        return None

    schedule_data = await run_in_threadpool(_resolve_route_sync)

    if not schedule_data:
        popular = await run_in_threadpool(FlightScheduleService.get_popular_routes, limit=10)
        return templates.TemplateResponse(
            request=request,
            name="flight_schedule/404.html",
            context={
                "popular_routes": popular,
                "invalid_route": route_slug.replace("-", " ").title()
            },
            status_code=404
        )

    # 301 Redirect alias to canonical slug (e.g. mumbai-bangalore -> mumbai-bengaluru)
    canonical_slug = f"{schedule_data['source_slug']}-{schedule_data['destination_slug']}"
    if route_slug != canonical_slug:
        q_str = f"?stops={stops}" if stops else ""
        return RedirectResponse(url=f"/flight-schedule/{canonical_slug}.html{q_str}", status_code=301)

    all_flights = schedule_data["flights"]

    # Filter by stops if requested
    if stops == "nonstop":
        filtered_flights = [f for f in all_flights if f.get("stops", 0) == 0]
    elif stops == "withstop":
        filtered_flights = [f for f in all_flights if f.get("stops", 0) > 0]
    else:
        filtered_flights = all_flights

    direct_count = len([f for f in all_flights if f.get("stops", 0) == 0])
    connecting_count = len([f for f in all_flights if f.get("stops", 0) > 0])

    page_url = f"https://www.mapsofindia.com/flight-schedule/{schedule_data['source_slug']}-{schedule_data['destination_slug']}.html"
    seo_data = FlightScheduleService.generate_flight_seo_data(
        schedule_data["origin_airport"],
        schedule_data["destination_airport"],
        schedule_data["distance_km"],
        filtered_flights,
        page_url
    )

    return templates.TemplateResponse(
        request=request,
        name="flight_schedule/route_detail.html",
        context={
            "origin_airport": schedule_data["origin_airport"],
            "destination_airport": schedule_data["destination_airport"],
            "distance_km": schedule_data["distance_km"],
            "flights": filtered_flights,
            "all_flights": all_flights,
            "total_flights": len(filtered_flights),
            "unfiltered_total": len(all_flights),
            "direct_count": direct_count,
            "connecting_count": connecting_count,
            "stops_filter": stops,
            "reverse_slug": schedule_data["reverse_slug"],
            "source_slug": schedule_data["source_slug"],
            "destination_slug": schedule_data["destination_slug"],
            "page_url": page_url,
            "seo_title": seo_data["seo_title"],
            "meta_description": seo_data["meta_description"],
            "h1_title": seo_data["h1_title"],
            "intro_text": seo_data["intro_text"],
            "faq_items": seo_data["faq_items"],
            "schema_json": seo_data["schema_json"],
        }
    )


@router.get("/flight-schedule/flight-schedule-sitemap.xml")
async def flight_schedule_sitemap_xml():
    """Valid XML Sitemap of all flight schedule corridor URLs for search engine indexation."""
    routes = await run_in_threadpool(FlightScheduleService.get_all_route_slugs)
    airports = await run_in_threadpool(FlightScheduleService.get_all_airports)

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        '  <url>',
        '    <loc>https://www.mapsofindia.com/flight-schedule/</loc>',
        '    <changefreq>daily</changefreq>',
        '    <priority>1.0</priority>',
        '  </url>',
    ]

    # Add all city pairs
    for r in routes:
        loc = f"https://www.mapsofindia.com/flight-schedule/{r['slug']}.html"
        xml_lines.extend([
            '  <url>',
            f'    <loc>{html.escape(loc)}</loc>',
            '    <changefreq>daily</changefreq>',
            '    <priority>0.8</priority>',
            '  </url>',
        ])

    # Add city departures & arrivals
    for a in airports:
        slug = FlightScheduleService.clean_slug(a["city"])
        dep_loc = f"https://www.mapsofindia.com/flight-schedule/{slug}-flight-schedule.html"
        arr_loc = f"https://www.mapsofindia.com/flight-schedule/flights-to-{slug}.html"
        xml_lines.extend([
            '  <url>',
            f'    <loc>{html.escape(dep_loc)}</loc>',
            '    <changefreq>daily</changefreq>',
            '    <priority>0.7</priority>',
            '  </url>',
            '  <url>',
            f'    <loc>{html.escape(arr_loc)}</loc>',
            '    <changefreq>daily</changefreq>',
            '    <priority>0.7</priority>',
            '  </url>',
        ])

    xml_lines.append('</urlset>')
    return Response(content="\n".join(xml_lines), media_type="application/xml")


# ==========================================
# 2. JSON APIs FOR CLIENT SEARCH & AUTOCOMPLETE
# ==========================================

@router.get("/api/flight-schedule/autocomplete/airports")
async def autocomplete_airports_api(q: str = Query(..., min_length=1, max_length=80)):
    """Search airports and cities by name or IATA code."""
    return await run_in_threadpool(FlightScheduleService.autocomplete_airports, q)


@router.get("/api/flight-schedule/schedule")
async def get_flight_schedule_api(
    source: str = Query(..., max_length=80, description="Origin city or airport code"),
    destination: str = Query(..., max_length=80, description="Destination city or airport code")
):
    """JSON API to fetch flight schedule between two cities."""
    data = await run_in_threadpool(FlightScheduleService.get_route_schedule, source, destination)
    if not data:
        raise HTTPException(status_code=404, detail=f"No flight schedule found between '{source}' and '{destination}'")
    return data


@router.post("/api/flight-schedule/sync-live")
async def sync_live_airlabs_schedules_api(
    origin: str = Query(..., min_length=3, max_length=3, description="Origin airport code e.g. DEL"),
    destination: str = Query(..., min_length=3, max_length=3, description="Destination airport code e.g. BOM"),
    admin_user: dict = Depends(require_admin_role("superadmin", "admin")),
):
    """Admin-only: verifies route schedule status and logs audit event."""
    orig_clean = origin.strip().upper()
    dest_clean = destination.strip().upper()
    if not re.match(r"^[A-Z]{3}$", orig_clean) or not re.match(r"^[A-Z]{3}$", dest_clean):
        raise HTTPException(status_code=400, detail="Origin and destination must be valid 3-letter IATA codes.")
    await run_in_threadpool(
        AuditService.log_event,
        action="SYNC_ROUTE_CHECK",
        module="FLIGHT_SCHEDULES",
        event_category="ADMIN_ACTIVITY",
        outcome="SUCCESS",
        severity="MEDIUM",
        actor_id=admin_user.get("id"),
        actor_username=admin_user.get("username"),
        actor_role=admin_user.get("role"),
        resource_type="ROUTE_SCHEDULE",
        resource_id=f"{orig_clean}-{dest_clean}",
    )
    data = await run_in_threadpool(FlightScheduleService.get_route_schedule, orig_clean, dest_clean)
    return {
        "status": "success",
        "message": f"Flight schedule lookup for {orig_clean} -> {dest_clean}",
        "total_flights": data["total_flights"] if data else 0,
        "sample_flights": data["flights"][:5] if data else []
    }

