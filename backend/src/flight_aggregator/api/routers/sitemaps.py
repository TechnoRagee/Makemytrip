"""
Sitemap Index, Robots.txt, and Section Sitemap Router.
Provides:
- GET /sitemap.xml (Master Sitemap Index linking all section sitemaps)
- GET /robots.txt (Search crawler directives + Sitemap pointer)
- Dedicated XML sitemaps per website section (main, flight-schedule, hotels, buses, railway, city-bus networks)
"""

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

from flight_aggregator.cache import cached_query
from flight_aggregator.cache.sections import TTL_SITEMAP
from flight_aggregator.services.sitemap_service import (
    SitemapService,
    build_sitemap_index_xml,
    build_urlset_xml,
    resolve_sitemap_base_url,
)

router = APIRouter(tags=["Sitemaps & SEO Index"])


@router.get("/sitemap.xml", include_in_schema=False)
@router.get("/sitemap_index.xml", include_in_schema=False)
async def root_sitemap_index(request: Request):
    """Master XML Sitemap Index pointing to each separate website section XML file."""
    base_url = resolve_sitemap_base_url(request)
    xml_body = build_sitemap_index_xml(base_url)
    return Response(content=xml_body, media_type="application/xml")


@router.get("/robots.txt", include_in_schema=False)
async def robots_txt(request: Request):
    """Robots directives with master sitemap location."""
    base_url = resolve_sitemap_base_url(request).rstrip("/")
    body = "\n".join([
        "User-agent: *",
        "Disallow: /admin",
        "Disallow: /admin/",
        "Disallow: /api/",
        "",
        f"Sitemap: {base_url}/sitemap.xml",
    ])
    return PlainTextResponse(content=body)


@router.get("/main/sitemap.xml", include_in_schema=False)
@router.get("/pages/sitemap.xml", include_in_schema=False)
async def main_pages_sitemap(request: Request):
    """XML sitemap of core website landing pages and section hubs."""
    base_url = resolve_sitemap_base_url(request)
    entries = await run_in_threadpool(SitemapService.get_main_pages_urls)
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


@router.get("/flight-schedule/sitemap.xml", include_in_schema=False)
async def flight_schedule_sitemap_alias(request: Request):
    """Dedicated XML sitemap for Flight Schedules section (/flight-schedule/sitemap.xml)."""
    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("flight_schedule:sitemap", TTL_SITEMAP, SitemapService.get_flight_schedule_urls)
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


@router.get("/railway-timetable/railway-timetable-sitemap.xml", include_in_schema=False)
async def railway_timetable_sitemap_alt(request: Request):
    """Named XML sitemap alias for Railway Timetable section."""
    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("rail:sitemap", TTL_SITEMAP, SitemapService.get_railway_timetable_urls)
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


@router.get("/hotels/sitemap.xml", include_in_schema=False)
@router.get("/hotels/hotels-sitemap.xml", include_in_schema=False)
@router.get("/hotels-india/sitemap.xml", include_in_schema=False)
async def hotels_sitemap(request: Request):
    """Dedicated XML sitemap containing all state, city, and individual hotel URLs."""
    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("hotels:sitemap", TTL_SITEMAP, SitemapService.get_hotels_urls)
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


@router.get("/buses/sitemap.xml", include_in_schema=False)
async def buses_sitemap(request: Request):
    """Dedicated XML sitemap for intercity & metro bus landing hubs."""
    base_url = resolve_sitemap_base_url(request)
    entries = await run_in_threadpool(SitemapService.get_buses_hub_urls)
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


@router.get("/dtc-bus-route/sitemap.xml", include_in_schema=False)
async def dtc_bus_sitemap_alias(request: Request):
    """Dedicated XML sitemap for all Delhi DTC bus routes."""
    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("city_bus:sitemap", TTL_SITEMAP, SitemapService.get_city_bus_urls, "Delhi", "dtc-bus-route")
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


@router.get("/best-bus-route/sitemap.xml", include_in_schema=False)
async def best_bus_sitemap_alias(request: Request):
    """Dedicated XML sitemap for all Mumbai BEST bus routes."""
    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("city_bus:sitemap", TTL_SITEMAP, SitemapService.get_city_bus_urls, "Mumbai", "best-bus-route")
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


@router.get("/bmtc-bus-route/sitemap.xml", include_in_schema=False)
async def bmtc_bus_sitemap_alias(request: Request):
    """Dedicated XML sitemap for all Bengaluru BMTC bus routes."""
    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("city_bus:sitemap", TTL_SITEMAP, SitemapService.get_city_bus_urls, "Bengaluru", "bmtc-bus-route")
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


@router.get("/mtc-bus-route/sitemap.xml", include_in_schema=False)
async def mtc_bus_sitemap_alias(request: Request):
    """Dedicated XML sitemap for all Chennai MTC bus routes."""
    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("city_bus:sitemap", TTL_SITEMAP, SitemapService.get_city_bus_urls, "Chennai", "mtc-bus-route")
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")
