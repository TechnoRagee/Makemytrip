"""
FastAPI Router for Metropolitan City Bus Routes (Delhi DTC, Mumbai BEST, Bengaluru BMTC, Chennai MTC):
- Server-Side Rendered (SSR) HTML pages with 100% SEO parity:
  - /{prefix}/ & /{prefix}/index.html
  - /{prefix}/route-for-{busno}.html
  - /{prefix}/bus-from-{source}-to-{destination}.html
  - /{prefix}/{prefix}-sitemap.xml
- Interactive JSON APIs for live autocomplete and client-side searching.
"""

import html
from pathlib import Path
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Request, Query, HTTPException, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from flight_aggregator.cache import cached_query
from flight_aggregator.cache.sections import TTL_AUTOCOMPLETE, TTL_SCHEDULES, TTL_SITEMAP
from flight_aggregator.services.dtc_bus_service import DTCBusService, CityBusService

# Setup Jinja2 Templates directory
TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(tags=["City Bus Routes & SEO SSR"])

CITY_METADATA: Dict[str, Dict[str, str]] = {
    "delhi": {
        "city_name": "Delhi",
        "operator_name": "DTC",
        "operator_full_name": "Delhi Transport Corporation (DTC)",
        "route_prefix": "dtc-bus-route",
    },
    "mumbai": {
        "city_name": "Mumbai",
        "operator_name": "BEST",
        "operator_full_name": "Brihanmumbai Electric Supply and Transport (BEST)",
        "route_prefix": "best-bus-route",
    },
    "bengaluru": {
        "city_name": "Bengaluru",
        "operator_name": "BMTC",
        "operator_full_name": "Bangalore Metropolitan Transport Corporation (BMTC)",
        "route_prefix": "bmtc-bus-route",
    },
    "chennai": {
        "city_name": "Chennai",
        "operator_name": "MTC",
        "operator_full_name": "Metropolitan Transport Corporation (MTC Chennai)",
        "route_prefix": "mtc-bus-route",
    },
}


async def _render_city_index(request: Request, city_key: str):
    meta = CITY_METADATA[city_key]
    routes = await cached_query("city_bus:routes", TTL_SCHEDULES, CityBusService.get_all_routes, city=meta["city_name"])
    return templates.TemplateResponse(
        request=request,
        name="dtc_bus/index.html",
        context={
            "routes": routes,
            "city_name": meta["city_name"],
            "operator_name": meta["operator_name"],
            "operator_full_name": meta["operator_full_name"],
            "route_prefix": meta["route_prefix"],
        }
    )


async def _render_city_route(request: Request, city_key: str, busno: str):
    meta = CITY_METADATA[city_key]
    cleaned_bus_no = busno.replace("-", " ").strip()
    bus_data = await cached_query("city_bus:route", TTL_SCHEDULES, CityBusService.get_route_details, busno, city=meta["city_name"])

    if not bus_data:
        raise HTTPException(status_code=404, detail=f"{meta['operator_name']} Bus Route '{cleaned_bus_no}' not found")

    bus_no_upper = cleaned_bus_no.upper()
    canonical_slug = busno.lower()

    return templates.TemplateResponse(
        request=request,
        name="dtc_bus/buses.html",
        context={
            "bus_data": bus_data,
            "bus_no_upper": bus_no_upper,
            "canonical_slug": canonical_slug,
            "city_name": meta["city_name"],
            "operator_name": meta["operator_name"],
            "operator_full_name": meta["operator_full_name"],
            "route_prefix": meta["route_prefix"],
        }
    )


async def _render_city_from_to(request: Request, city_key: str, source: str, destination: str):
    meta = CITY_METADATA[city_key]
    results = await cached_query("city_bus:between", TTL_SCHEDULES, CityBusService.find_buses_between, source, destination, city=meta["city_name"])

    return templates.TemplateResponse(
        request=request,
        name="dtc_bus/busdetails.html",
        context={
            "source": results["source"],
            "destination": results["destination"],
            "matching_buses": results["matching_buses"],
            "total_buses": results["total_buses"],
            "city_name": meta["city_name"],
            "operator_name": meta["operator_name"],
            "operator_full_name": meta["operator_full_name"],
            "route_prefix": meta["route_prefix"],
        }
    )


async def _render_city_sitemap(request: Request, city_key: str):
    from flight_aggregator.services.sitemap_service import SitemapService, build_urlset_xml, resolve_sitemap_base_url

    meta = CITY_METADATA[city_key]
    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("city_bus:sitemap", TTL_SITEMAP, SitemapService.get_city_bus_urls, meta["city_name"], meta["route_prefix"])
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


# -------------------------------------------------------------
# 1. Delhi DTC Bus Routes
# -------------------------------------------------------------

@router.get("/dtc-bus-route/", response_class=HTMLResponse, include_in_schema=False)
@router.get("/dtc-bus-route/index.html", response_class=HTMLResponse, include_in_schema=False)
async def dtc_index(request: Request):
    return await _render_city_index(request, "delhi")

@router.get("/dtc-bus-route/route-for-{busno}.html", response_class=HTMLResponse, include_in_schema=False)
async def dtc_single_route(request: Request, busno: str):
    return await _render_city_route(request, "delhi", busno)

@router.get("/dtc-bus-route/bus-from-{source}-to-{destination}.html", response_class=HTMLResponse, include_in_schema=False)
async def dtc_from_to(request: Request, source: str, destination: str):
    return await _render_city_from_to(request, "delhi", source, destination)

@router.get("/dtc-bus-route/dtc-bus-route-sitemap.xml", include_in_schema=False)
async def dtc_sitemap(request: Request):
    return await _render_city_sitemap(request, "delhi")


# -------------------------------------------------------------
# 2. Mumbai BEST Bus Routes
# -------------------------------------------------------------

@router.get("/best-bus-route/", response_class=HTMLResponse, include_in_schema=False)
@router.get("/best-bus-route/index.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/mumbai-bus-route/", response_class=HTMLResponse, include_in_schema=False)
@router.get("/mumbai-bus-route/index.html", response_class=HTMLResponse, include_in_schema=False)
async def best_index(request: Request):
    return await _render_city_index(request, "mumbai")

@router.get("/best-bus-route/route-for-{busno}.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/mumbai-bus-route/route-for-{busno}.html", response_class=HTMLResponse, include_in_schema=False)
async def best_single_route(request: Request, busno: str):
    return await _render_city_route(request, "mumbai", busno)

@router.get("/best-bus-route/bus-from-{source}-to-{destination}.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/mumbai-bus-route/bus-from-{source}-to-{destination}.html", response_class=HTMLResponse, include_in_schema=False)
async def best_from_to(request: Request, source: str, destination: str):
    return await _render_city_from_to(request, "mumbai", source, destination)

@router.get("/best-bus-route/best-bus-route-sitemap.xml", include_in_schema=False)
async def best_sitemap(request: Request):
    return await _render_city_sitemap(request, "mumbai")


# -------------------------------------------------------------
# 3. Bengaluru BMTC Bus Routes
# -------------------------------------------------------------

@router.get("/bmtc-bus-route/", response_class=HTMLResponse, include_in_schema=False)
@router.get("/bmtc-bus-route/index.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/bengaluru-bus-route/", response_class=HTMLResponse, include_in_schema=False)
@router.get("/bengaluru-bus-route/index.html", response_class=HTMLResponse, include_in_schema=False)
async def bmtc_index(request: Request):
    return await _render_city_index(request, "bengaluru")

@router.get("/bmtc-bus-route/route-for-{busno}.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/bengaluru-bus-route/route-for-{busno}.html", response_class=HTMLResponse, include_in_schema=False)
async def bmtc_single_route(request: Request, busno: str):
    return await _render_city_route(request, "bengaluru", busno)

@router.get("/bmtc-bus-route/bus-from-{source}-to-{destination}.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/bengaluru-bus-route/bus-from-{source}-to-{destination}.html", response_class=HTMLResponse, include_in_schema=False)
async def bmtc_from_to(request: Request, source: str, destination: str):
    return await _render_city_from_to(request, "bengaluru", source, destination)

@router.get("/bmtc-bus-route/bmtc-bus-route-sitemap.xml", include_in_schema=False)
async def bmtc_sitemap(request: Request):
    return await _render_city_sitemap(request, "bengaluru")


# -------------------------------------------------------------
# 4. Chennai MTC Bus Routes
# -------------------------------------------------------------

@router.get("/mtc-bus-route/", response_class=HTMLResponse, include_in_schema=False)
@router.get("/mtc-bus-route/index.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/chennai-bus-route/", response_class=HTMLResponse, include_in_schema=False)
@router.get("/chennai-bus-route/index.html", response_class=HTMLResponse, include_in_schema=False)
async def mtc_index(request: Request):
    return await _render_city_index(request, "chennai")

@router.get("/mtc-bus-route/route-for-{busno}.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/chennai-bus-route/route-for-{busno}.html", response_class=HTMLResponse, include_in_schema=False)
async def mtc_single_route(request: Request, busno: str):
    return await _render_city_route(request, "chennai", busno)

@router.get("/mtc-bus-route/bus-from-{source}-to-{destination}.html", response_class=HTMLResponse, include_in_schema=False)
@router.get("/chennai-bus-route/bus-from-{source}-to-{destination}.html", response_class=HTMLResponse, include_in_schema=False)
async def mtc_from_to(request: Request, source: str, destination: str):
    return await _render_city_from_to(request, "chennai", source, destination)

@router.get("/mtc-bus-route/mtc-bus-route-sitemap.xml", include_in_schema=False)
async def mtc_sitemap(request: Request):
    return await _render_city_sitemap(request, "chennai")


# -------------------------------------------------------------
# 5. Multi-City Autocomplete & JSON API Endpoints
# -------------------------------------------------------------

@router.get("/api/city-bus/autocomplete/stops")
async def api_city_autocomplete_stops(
    q: str = Query("", min_length=1, max_length=80, description="Stop prefix"),
    city: Optional[str] = Query(None, max_length=50, description="City: Delhi, Mumbai, Bengaluru, Chennai")
):
    """Multi-city autocomplete for transit stops."""
    return await cached_query("city_bus:ac_stops", TTL_AUTOCOMPLETE, CityBusService.autocomplete_stops, q.strip().lower(), city=city)


@router.get("/api/city-bus/autocomplete/buses")
async def api_city_autocomplete_buses(
    q: str = Query("", min_length=1, max_length=80, description="Bus number prefix"),
    city: Optional[str] = Query(None, max_length=50, description="City: Delhi, Mumbai, Bengaluru, Chennai")
):
    """Multi-city autocomplete for bus numbers."""
    return await cached_query("city_bus:ac_buses", TTL_AUTOCOMPLETE, CityBusService.autocomplete_buses, q.strip().lower(), city=city)


# Backwards compatibility endpoints for Delhi
@router.get("/api/dtc-bus/autocomplete/stops")
async def api_dtc_autocomplete_stops(q: str = Query("", min_length=1, max_length=80)):
    return await cached_query("city_bus:ac_stops", TTL_AUTOCOMPLETE, CityBusService.autocomplete_stops, q.strip().lower(), city="Delhi")


@router.get("/api/dtc-bus/autocomplete/buses")
async def api_dtc_autocomplete_buses(q: str = Query("", min_length=1, max_length=80)):
    return await cached_query("city_bus:ac_buses", TTL_AUTOCOMPLETE, CityBusService.autocomplete_buses, q.strip().lower(), city="Delhi")


@router.get("/api/dtc-bus/routes")
async def api_dtc_get_all_routes(limit: Optional[int] = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    return await cached_query("city_bus:routes", TTL_SCHEDULES, CityBusService.get_all_routes, city="Delhi", limit=limit, offset=offset)


@router.get("/api/dtc-bus/routes/{bus_no}")
async def api_dtc_get_route(bus_no: str):
    data = await cached_query("city_bus:route", TTL_SCHEDULES, CityBusService.get_route_details, bus_no, city="Delhi")
    if not data:
        raise HTTPException(status_code=404, detail="Route not found")
    return data
