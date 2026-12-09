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
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from flight_aggregator.core.database import get_db_session
from flight_aggregator.core.logging import logger
from flight_aggregator.schemas.railway import TrainSearchRequest
from flight_aggregator.services.train_service import TrainService
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService
from flight_aggregator.services.railway_fare_engine import RailwayFareEngine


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
    categories = await run_in_threadpool(RailwayTimetableService.get_premier_trains_by_category)
    corridors = await run_in_threadpool(RailwayTimetableService.get_popular_corridors)
    stations = await run_in_threadpool(RailwayTimetableService.get_top_stations, limit=36)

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
    data = await run_in_threadpool(RailwayTimetableService.get_trains_to_destination, destination)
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
    data = await run_in_threadpool(RailwayTimetableService.get_trains_between_stations, source, destination)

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
    data = await run_in_threadpool(
        RailwayTimetableService.get_train_schedule,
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

    data = await run_in_threadpool(RailwayTimetableService.get_train_schedule, slug=clean_id, trainno=trainno)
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
async def railway_sitemap():
    """Generates an XML sitemap for SEO indexing of railway timetable pages."""
    categories = await run_in_threadpool(RailwayTimetableService.get_premier_trains_by_category)
    corridors = await run_in_threadpool(RailwayTimetableService.get_popular_corridors)
    stations = await run_in_threadpool(RailwayTimetableService.get_top_stations, limit=50)

    urls = [
        "https://www.mapsofindia.com/railway-timetable/",
        "https://www.mapsofindia.com/railway-timetable/index.html",
    ]

    for c in corridors:
        urls.append(f"https://www.mapsofindia.com{c['route_url']}")

    for s in stations:
        urls.append(f"https://www.mapsofindia.com{s['url']}")

    for cat_name, train_list in categories.items():
        for t in train_list[:15]:
            urls.append(f"https://www.mapsofindia.com/railway-timetable/{t['slug']}.html")

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    ]
    for u in urls:
        xml_lines.append(f"  <url><loc>{html.escape(u)}</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>")
    xml_lines.append('</urlset>')

    return Response(content="\n".join(xml_lines), media_type="application/xml")


# ==========================================
# 2. CLIENT-SIDE JSON APIs
# ==========================================

@router.get("/api/railway-timetable/stations")
async def api_search_stations(term: str = Query("", min_length=1, max_length=80), limit: int = Query(12, ge=1, le=30)):
    """Live JSON autocomplete endpoint for railway station codes and names."""
    return await run_in_threadpool(RailwayTimetableService.search_stations, term, limit=limit)


@router.get("/api/railway-timetable/trains")
async def api_search_trains(term: str = Query("", min_length=1, max_length=80), limit: int = Query(12, ge=1, le=30)):
    """Live JSON autocomplete endpoint for train numbers and names."""
    return await run_in_threadpool(RailwayTimetableService.search_trains, term, limit=limit)


@router.get("/api/railway-timetable/check")
async def api_check_train(train: str = Query("", max_length=120)):
    """Exact parity with legacy train/check.php: returns the canonical SEO slug for a selected train."""
    num_match = re.search(r"\b(\d{4,5})\b", train)
    tno = num_match.group(1) if num_match else None
    data = await run_in_threadpool(RailwayTimetableService.get_train_schedule, trainno=tno)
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
    session: AsyncSession = Depends(get_db_session)
):
    """
    Hydrates authentic, real-time class fares and berth telemetry across all trains
    using the dynamic IRCTC RailwayFareEngine and live Train API integration.
    Accounts for distance telescoping, train class configurations, and date seasonality
    (October standard, November Diwali/Chhath surge, December holiday surge, Tatkal quota).
    """
    target_date = travel_date or date.today()
    q = (quota or "GN").upper()

    trains_by_number: Dict[str, Any] = {}
    total_trains = 0

    # 1. Single train schedule mode (if trainno is provided)
    if trainno:
        clean_no = str(int(trainno)) if trainno.isdigit() else trainno
        sched = await run_in_threadpool(RailwayTimetableService.get_train_schedule, trainno=clean_no)
        if sched:
            t_num = int(clean_no) if clean_no.isdigit() else 0
            t_type = sched.get("traintype") or "Express"
            dist = sched.get("total_distance_km") or 600
            fares_calc = RailwayFareEngine.calculate_train_fares(t_num, t_type, dist, target_date, q)

            classes = fares_calc["classes"]
            if travel_class:
                classes = [c for c in classes if c["travel_class"] == travel_class.upper()]

            trains_by_number[clean_no] = {
                "train_number": clean_no,
                "name": sched.get("trainname", ""),
                "train_type": t_type,
                "origin": {"name": sched.get("origin", ""), "station_code": ""},
                "destination": {"name": sched.get("destination", ""), "station_code": ""},
                "departure_time": sched.get("dept_time", ""),
                "arrival_time": sched.get("arrv_time", ""),
                "duration_minutes": sched.get("duration", ""),
                "distance_km": dist,
                "season_tag": fares_calc["season_tag"],
                "surge_multiplier": fares_calc["surge_multiplier"],
                "fares": classes,
                "starting_fare": fares_calc["starting_fare"],
                "primary_availability": fares_calc["primary_availability"],
            }
            total_trains = 1

    # 2. Route trains mode (origin & destination)
    if origin and destination:
        route_data = await run_in_threadpool(RailwayTimetableService.get_trains_between_stations, origin, destination)
        timetable_trains = route_data.get("trains", [])

        for t in timetable_trains:
            raw_no = str(t.get("trainno", ""))
            clean_num = str(int(raw_no)) if raw_no.isdigit() else raw_no
            t_num = int(clean_num) if clean_num.isdigit() else 0
            t_type = t.get("traintype") or "Express"
            dist = t.get("distance_km") or 500

            fares_calc = RailwayFareEngine.calculate_train_fares(t_num, t_type, dist, target_date, q)
            classes = fares_calc["classes"]
            if travel_class:
                classes = [c for c in classes if c["travel_class"] == travel_class.upper()]

            trains_by_number[clean_num] = {
                "train_number": raw_no,
                "name": t.get("trainname", ""),
                "train_type": t_type,
                "origin": {"name": origin, "station_code": ""},
                "destination": {"name": destination, "station_code": ""},
                "departure_time": t.get("dept_time", ""),
                "arrival_time": t.get("arrv_time", ""),
                "duration_minutes": t.get("duration", ""),
                "distance_km": dist,
                "season_tag": fares_calc["season_tag"],
                "surge_multiplier": fares_calc["surge_multiplier"],
                "fares": classes,
                "starting_fare": fares_calc["starting_fare"],
                "primary_availability": fares_calc["primary_availability"],
            }

        total_trains = len(trains_by_number)

    # 3. If live booking backend has additional trains/inventory, merge them
    try:
        if origin and destination:
            req = TrainSearchRequest(
                origin=origin,
                destination=destination,
                travel_date=target_date,
                travel_class=travel_class,
                quota=q,
                page=1,
                page_size=50,
            )
            res = await TrainService.search(session, req)
            for t in res.trains:
                clean_num = str(int(t.train_number)) if t.train_number.isdigit() else t.train_number
                if clean_num not in trains_by_number or not trains_by_number[clean_num].get("fares"):
                    trains_by_number[clean_num] = {
                        "train_number": t.train_number,
                        "name": t.name,
                        "train_type": t.train_type,
                        "origin": t.origin.model_dump(),
                        "destination": t.destination.model_dump(),
                        "departure_time": t.departure_time.strftime("%H:%M") if t.departure_time else "",
                        "arrival_time": t.arrival_time.strftime("%H:%M") if t.arrival_time else "",
                        "duration_minutes": t.duration_minutes,
                        "fares": [f.model_dump() for f in t.fares],
                        "starting_fare": min([f.total_fare for f in t.fares]) if t.fares else None,
                        "primary_availability": t.fares[0].availability_status if t.fares else "AVAILABLE",
                    }
            if total_trains == 0:
                total_trains = res.total_trains
    except Exception as e:
        logger.warning(f"Train fare lookup failed for {origin}->{destination}: {e}")

    return {
        "origin": origin or "",
        "destination": destination or "",
        "travel_date": target_date.isoformat(),
        "quota": q,
        "total_trains": total_trains,
        "trains": trains_by_number,
    }

