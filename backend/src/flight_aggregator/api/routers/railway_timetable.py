"""
FastAPI Router for Indian Railways Timetables & SEO SSR Pages:
- 100% SEO URL parity with legacy Indian Railway timetable directory:
  - /railway-timetable/ & /railway-timetable/index.html
  - /railway-timetable/trains-to-{destination}.html
  - /railway-timetable/trains-from-{source}-to-{destination}.html
  - /railway-timetable/{source}-to-{destination}-route-of-{train}.html
  - /railway-timetable/{trainno}.html
  - /railway-timetable/sitemap.xml
- Interactive JSON APIs for live autocomplete and client-side searching:
  - /api/railway-timetable/stations
  - /api/railway-timetable/trains
  - /api/railway-timetable/check
"""

import html
import re
from datetime import date
from pathlib import Path
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Request, Query, HTTPException, Response, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from flight_aggregator.cache import cached_query
from flight_aggregator.cache.sections import TTL_AUTOCOMPLETE, TTL_SCHEDULES, TTL_SITEMAP
from flight_aggregator.core.logging import logger
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService


TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(tags=["Railway Timetable SSR & SEO"])


# ==========================================
# 1. SSR HTML ENDPOINTS
# ==========================================

@router.get("/railway-timetable/", response_class=HTMLResponse)
@router.get("/railway-timetable/index.html", response_class=HTMLResponse)
async def railway_timetable_index(request: Request):
    """Master Railway Timetable directory with premier train tabs, search, and hubs."""
    categories = await cached_query("rail:premier", TTL_SCHEDULES, RailwayTimetableService.get_premier_trains_by_category)
    corridors = await cached_query("rail:corridors", TTL_SCHEDULES, RailwayTimetableService.get_popular_corridors)
    stations = await cached_query("rail:top_stations", TTL_SCHEDULES, RailwayTimetableService.get_top_stations, limit=36)

    return templates.TemplateResponse(
        request=request,
        name="railway_timetable/index.html",
        context={
            "categories": categories,
            "corridors": corridors,
            "stations": stations,
        }
    )


@router.get("/railway-timetable/trains-to-{destination}.html", response_class=HTMLResponse)
async def trains_to_destination_page(request: Request, destination: str):
    """SSR page listing trains and origins connecting to a specific destination station/city."""
    data = await cached_query("rail:to", TTL_SCHEDULES, RailwayTimetableService.get_trains_to_destination, destination)
    if not data or not data.get("trains"):
        return templates.TemplateResponse(
            request=request,
            name="railway_timetable/not_found.html",
            context={
                "title": f"No Trains Found for '{destination.replace('-', ' ').title()}'",
                "message": f"We could not locate scheduled trains terminating at station '{destination.replace('-', ' ').title()}'. Please check the spelling or search another railway station."
            },
            status_code=404
        )

    return templates.TemplateResponse(
        request=request,
        name="railway_timetable/trains_to_city.html",
        context={
            "destination": data["destination"],
            "dest_code": data["dest_code"],
            "dest_slug": data["dest_slug"],
            "total_trains": data["total_trains"],
            "origins": data["origins"],
            "trains": data["trains"],
        }
    )


@router.get("/railway-timetable/trains-from-{source}-to-{destination}.html", response_class=HTMLResponse)
async def trains_between_stations_page(request: Request, source: str, destination: str):
    """SSR page for all scheduled trains running between source and destination stations."""
    data = await cached_query("rail:between", TTL_SCHEDULES, RailwayTimetableService.get_trains_between_stations, source, destination)

    # If neither station could be identified in the database, return 404 HTML
    if not data or not (data.get("source_found") or data.get("dest_found")):
        return templates.TemplateResponse(
            request=request,
            name="railway_timetable/not_found.html",
            context={
                "title": f"Route Not Found: {source.replace('-', ' ').title()} to {destination.replace('-', ' ').title()}",
                "message": f"Neither '{source.replace('-', ' ').title()}' nor '{destination.replace('-', ' ').title()}' could be found in the railway database. Please verify the station names or search popular corridors."
            },
            status_code=404
        )

    src_display = data.get("source") if data and data.get("source") else source.replace("-", " ").title()
    dest_display = data.get("destination") if data and data.get("destination") else destination.replace("-", " ").title()
    train_count = data.get("train_count", 0) if data else 0
    trains_list = data.get("trains", []) if data else []

    return templates.TemplateResponse(
        request=request,
        name="railway_timetable/route_trains.html",
        context={
            "source": src_display,
            "destination": dest_display,
            "source_slug": data.get("source_slug", source) if data else source,
            "dest_slug": data.get("dest_slug", destination) if data else destination,
            "train_count": train_count,
            "trains": trains_list,
        }
    )


@router.get("/railway-timetable/{source}-to-{destination}-route-of-{train}.html", response_class=HTMLResponse)
async def train_full_route_page(request: Request, source: str, destination: str, train: str):
    """SSR page displaying the complete halt itinerary and schedule for a specific train."""
    full_slug = f"{source}-to-{destination}-route-of-{train}"
    data = await cached_query(
        "rail:schedule", TTL_SCHEDULES, RailwayTimetableService.get_train_schedule,
        slug=full_slug,
        source=source,
        destination=destination,
        train_name=train
    )

    if not data:
        return templates.TemplateResponse(
            request=request,
            name="railway_timetable/not_found.html",
            context={
                "title": f"Schedule Not Found for {train.replace('-', ' ').title()}",
                "message": f"No timetable found for '{train.replace('-', ' ').title()}' between {source.replace('-', ' ').title()} and {destination.replace('-', ' ').title()}."
            },
            status_code=404
        )

    return templates.TemplateResponse(
        request=request,
        name="railway_timetable/train_schedule.html",
        context={
            "train": data,
        }
    )


@router.get("/railway-timetable/{identifier}.html", response_class=HTMLResponse)
async def train_shortcut_lookup(request: Request, identifier: str):
    """
    Shortcut route for direct train number or slug lookups.
    Example: /railway-timetable/12951.html or /railway-timetable/12951-mumbai-rajdhani.html
    """
    clean_id = identifier.strip().lower()
    
    # Check if number
    num_match = re.match(r"^(\d+)", clean_id)
    trainno = num_match.group(1) if num_match else None

    data = await cached_query("rail:schedule", TTL_SCHEDULES, RailwayTimetableService.get_train_schedule, slug=clean_id, trainno=trainno)
    if not data:
        return templates.TemplateResponse(
            request=request,
            name="railway_timetable/not_found.html",
            context={
                "title": f"Train #{identifier} Not Found",
                "message": f"Could not find an official schedule matching train '{identifier}'."
            },
            status_code=404
        )

    # If accessed via a generic number, redirect to the canonical slug URL
    if identifier.isdigit() and data.get("slug"):
        return RedirectResponse(url=f"/railway-timetable/{data['slug']}.html", status_code=301)

    return templates.TemplateResponse(
        request=request,
        name="railway_timetable/train_schedule.html",
        context={
            "train": data,
        }
    )


@router.get("/railway-timetable/sitemap.xml")
async def railway_sitemap(request: Request):
    """Generates an XML sitemap containing all railway corridors, stations, and trains."""
    from flight_aggregator.services.sitemap_service import SitemapService, build_urlset_xml, resolve_sitemap_base_url

    base_url = resolve_sitemap_base_url(request)
    entries = await cached_query("rail:sitemap", TTL_SITEMAP, SitemapService.get_railway_timetable_urls)
    return Response(content=build_urlset_xml(base_url, entries), media_type="application/xml")


# ==========================================
# 2. CLIENT-SIDE JSON APIs
# ==========================================

@router.get("/api/railway-timetable/stations")
async def api_search_stations(term: str = Query("", min_length=1, max_length=80), limit: int = Query(12, ge=1, le=30)):
    """Live JSON autocomplete endpoint for railway station codes and names."""
    return await cached_query("rail:ac_stations", TTL_AUTOCOMPLETE, RailwayTimetableService.search_stations, term.strip().lower(), limit=limit)


@router.get("/api/railway-timetable/trains")
async def api_search_trains(term: str = Query("", min_length=1, max_length=80), limit: int = Query(12, ge=1, le=30)):
    """Live JSON autocomplete endpoint for train numbers and names."""
    return await cached_query("rail:ac_trains", TTL_AUTOCOMPLETE, RailwayTimetableService.search_trains, term.strip().lower(), limit=limit)


@router.get("/api/railway-timetable/check")
async def api_check_train(train: str = Query("", max_length=120)):
    """Exact parity with legacy train/check.php: returns the canonical SEO slug for a selected train."""
    num_match = re.search(r"\b(\d{4,5})\b", train)
    tno = num_match.group(1) if num_match else None
    data = await cached_query("rail:schedule", TTL_SCHEDULES, RailwayTimetableService.get_train_schedule, trainno=tno)
    if data and data.get("slug"):
        return {"slug": data["slug"], "url": f"/railway-timetable/{data['slug']}.html"}
    return {"slug": "", "url": ""}


@router.get("/api/railway-timetable/live-fares")
async def api_live_train_fares(
    origin: Optional[str] = Query(None, description="Origin station code or city name"),
    destination: Optional[str] = Query(None, description="Destination station code or city name"),
    trainno: Optional[str] = Query(None, description="Optional train number for single train schedule"),
    travel_date: Optional[date] = Query(None, description="Travel date YYYY-MM-DD"),
    travel_class: Optional[str] = Query(None, description="Optional class filter (1A, 2A, 3A, SL, CC)"),
    quota: Optional[str] = Query("GN", description="Railway quota (GN, TATKAL, LADIES)"),
):
    """
    Train list for the fare columns of the railway pages.

    No real fare/availability source (IRCTC) is integrated, so every train is returned with
    ``fares: []`` and the pages show "Fare unavailable". Fares used to be computed by a formula
    (distance x rate x calendar "season" surge) with fixed availability strings and presented
    as live IRCTC data; that engine has been removed. Mock train collection is no longer
    triggered from here either (it wrote generated schedules into the database on page views).
    """
    target_date = travel_date or date.today()
    q = (quota or "GN").upper()

    def _entry(train_number, name, train_type, origin_name, dest_name, dep, arr, duration, distance):
        return {
            "train_number": train_number,
            "name": name,
            "train_type": train_type,
            "origin": {"name": origin_name, "station_code": ""},
            "destination": {"name": dest_name, "station_code": ""},
            "departure_time": dep,
            "arrival_time": arr,
            "duration_minutes": duration,
            "distance_km": distance,
            "season_tag": None,
            "fares": [],
            "starting_fare": None,
            "primary_availability": None,
            "fare_status": "unavailable",
        }

    trains_by_number: Dict[str, Any] = {}

    if trainno:
        clean_no = str(int(trainno)) if trainno.isdigit() else trainno
        sched = await cached_query("rail:schedule", TTL_SCHEDULES, RailwayTimetableService.get_train_schedule, trainno=clean_no)
        if sched:
            trains_by_number[clean_no] = _entry(
                clean_no, sched.get("trainname", ""), sched.get("traintype") or "", sched.get("origin", ""),
                sched.get("destination", ""), sched.get("dept_time", ""), sched.get("arrv_time", ""),
                sched.get("duration", ""), sched.get("total_distance_km"),
            )

    if origin and destination:
        route_data = await cached_query("rail:between", TTL_SCHEDULES, RailwayTimetableService.get_trains_between_stations, origin, destination)
        for t in route_data.get("trains", []):
            raw_no = str(t.get("trainno", ""))
            clean_num = str(int(raw_no)) if raw_no.isdigit() else raw_no
            trains_by_number[clean_num] = _entry(
                raw_no, t.get("trainname", ""), t.get("traintype") or "", origin, destination,
                t.get("dept_time", ""), t.get("arrv_time", ""), t.get("duration", ""), t.get("distance_km"),
            )

    return {
        "origin": origin or "",
        "destination": destination or "",
        "travel_date": target_date.isoformat(),
        "quota": q,
        "fare_source": None,
        "total_trains": len(trains_by_number),
        "trains": trains_by_number,
    }

