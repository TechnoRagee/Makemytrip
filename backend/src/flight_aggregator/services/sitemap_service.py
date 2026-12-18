"""
Centralized XML Sitemap & Sitemap Index generator covering every public website section:
- Root Sitemap Index (/sitemap.xml)
- Main & Landing Pages (/main/sitemap.xml)
- Flight Schedules (/flight-schedule/sitemap.xml, /flight-schedule/flight-schedule-sitemap.xml)
- Railway Timetables (/railway-timetable/sitemap.xml)
- Hotels Directory & Properties (/hotels/sitemap.xml)
- Buses Hub (/buses/sitemap.xml)
- City Bus Networks: DTC, BEST, BMTC, MTC (/{prefix}/sitemap.xml & /{prefix}/{prefix}-sitemap.xml)
"""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

from fastapi import Request

from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.core.logging import logger
from flight_aggregator.services.dtc_bus_service import CityBusService
from flight_aggregator.services.flight_schedule_service import FlightScheduleService
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService, train_slug

_DEFAULT_CANONICAL_BASE = "https://www.mapsofindia.com"
_SAFE_NETLOC_RE = re.compile(r"^[A-Za-z0-9.-]+(?::\d{1,5})?$")

UrlEntry = Tuple[str, str, str]  # (path, changefreq, priority)

SECTION_SITEMAP_PATHS: List[str] = [
    "/main/sitemap.xml",
    "/flight-schedule/sitemap.xml",
    "/railway-timetable/sitemap.xml",
    "/hotels/sitemap.xml",
    "/buses/sitemap.xml",
    "/dtc-bus-route/sitemap.xml",
    "/best-bus-route/sitemap.xml",
    "/bmtc-bus-route/sitemap.xml",
    "/mtc-bus-route/sitemap.xml",
]


def resolve_sitemap_base_url(request: Optional[Request] = None) -> str:
    """
    Resolve a safe base URL for sitemap <loc> tags.
    Uses settings.SITE_BASE_URL when configured, else the validated request origin
    (falling back to https://www.mapsofindia.com for TestClient's 'testserver'/'test').
    """
    configured = (settings.SITE_BASE_URL or "").strip().rstrip("/")
    if configured:
        return configured

    if request is not None:
        scheme = "https" if (request.url.scheme or "").lower() == "https" else "http"
        netloc = (request.url.netloc or "").strip()
        hostname = netloc.split(":", 1)[0].lower()
        if netloc and hostname not in ("testserver", "test") and _SAFE_NETLOC_RE.match(netloc):
            return f"{scheme}://{netloc}"

    return _DEFAULT_CANONICAL_BASE


def _encode_path_segment(segment: str) -> str:
    return quote(str(segment or "").strip(), safe="-_.~")


def _dedupe_entries(entries: List[UrlEntry]) -> List[UrlEntry]:
    """Preserve first-seen order while removing duplicate URL paths."""
    seen = set()
    unique: List[UrlEntry] = []
    for path, changefreq, priority in entries:
        if path not in seen:
            seen.add(path)
            unique.append((path, changefreq, priority))
    return unique


def build_sitemap_index_xml(base_url: str, section_paths: Optional[List[str]] = None) -> str:
    """Generate valid Sitemaps 0.9 <sitemapindex> XML referencing all section sitemaps."""
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    paths = section_paths or SECTION_SITEMAP_PATHS
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    base = base_url.rstrip("/")
    for rel_path in dict.fromkeys(paths):
        full_loc = f"{base}{rel_path}"
        lines.extend([
            "  <sitemap>",
            f"    <loc>{xml_escape(full_loc)}</loc>",
            f"    <lastmod>{today_utc}</lastmod>",
            "  </sitemap>",
        ])
    lines.append("</sitemapindex>")
    return "\n".join(lines)


def build_urlset_xml(base_url: str, entries: List[UrlEntry]) -> str:
    """Generate valid Sitemaps 0.9 <urlset> XML with deduplication and XML entity escaping."""
    base = base_url.rstrip("/")
    deduped: Dict[str, Tuple[str, str]] = {}
    for path, changefreq, priority in entries:
        clean_path = path if path.startswith("/") else f"/{path}"
        if clean_path not in deduped:
            deduped[clean_path] = (changefreq, priority)

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for rel_path, (changefreq, priority) in deduped.items():
        full_loc = f"{base}{rel_path}"
        lines.extend([
            "  <url>",
            f"    <loc>{xml_escape(full_loc)}</loc>",
            f"    <changefreq>{xml_escape(changefreq)}</changefreq>",
            f"    <priority>{xml_escape(priority)}</priority>",
            "  </url>",
        ])
    lines.append("</urlset>")
    return "\n".join(lines)


class SitemapService:
    """Collects section URLs and builds separate section XML sitemaps + root sitemap index."""

    @classmethod
    def get_main_pages_urls(cls) -> List[UrlEntry]:
        return [
            ("/", "daily", "1.0"),
            ("/flight-schedule/", "daily", "1.0"),
            ("/railway-timetable/", "daily", "1.0"),
            ("/hotels.html", "daily", "1.0"),
            ("/buses.html", "daily", "0.9"),
            ("/city-buses.html", "daily", "0.9"),
            ("/dtc-bus-route/", "daily", "0.9"),
            ("/best-bus-route/", "daily", "0.9"),
            ("/bmtc-bus-route/", "daily", "0.9"),
            ("/mtc-bus-route/", "daily", "0.9"),
        ]

    @classmethod
    def get_flight_schedule_urls(cls) -> List[UrlEntry]:
        routes = FlightScheduleService.get_all_route_slugs()
        airports = FlightScheduleService.get_all_airports()
        entries: List[UrlEntry] = [
            ("/flight-schedule/", "daily", "1.0"),
            ("/flight-schedule/index.html", "daily", "0.9"),
        ]
        for r in routes:
            slug = _encode_path_segment(r.get("slug", ""))
            if slug:
                entries.append((f"/flight-schedule/{slug}.html", "daily", "0.8"))
        for a in airports:
            city_slug = _encode_path_segment(FlightScheduleService.clean_slug(a.get("city", "")))
            if city_slug:
                entries.append((f"/flight-schedule/{city_slug}-flight-schedule.html", "daily", "0.7"))
                entries.append((f"/flight-schedule/flights-to-{city_slug}.html", "daily", "0.7"))
        return _dedupe_entries(entries)

    @classmethod
    def get_railway_timetable_urls(cls) -> List[UrlEntry]:
        corridors = RailwayTimetableService.get_all_corridors()
        entries: List[UrlEntry] = [
            ("/railway-timetable/", "daily", "1.0"),
            ("/railway-timetable/index.html", "daily", "0.9"),
        ]
        for c in corridors:
            route_url = (c.get("route_url") or "").strip()
            if route_url:
                entries.append((route_url, "weekly", "0.8"))

        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT station_slug
                FROM rail_stations
                WHERE station_slug IS NOT NULL AND CHAR_LENGTH(TRIM(station_slug)) > 0
                ORDER BY train_count DESC, station_slug ASC
                """
            )
            for row in cur.fetchall():
                raw = row["station_slug"] if isinstance(row, dict) else row[0]
                st_slug = _encode_path_segment(raw)
                if st_slug:
                    entries.append((f"/railway-timetable/trains-to-{st_slug}.html", "weekly", "0.7"))

            shared = RailwayTimetableService.shared_slugs(conn)
            cur.execute(
                """
                SELECT r.slug, r.trainno
                FROM rail_time r
                JOIN (SELECT MIN(id) AS id FROM rail_time GROUP BY trainno) first_row ON first_row.id = r.id
                WHERE r.slug IS NOT NULL AND CHAR_LENGTH(TRIM(r.slug)) > 0
                ORDER BY r.slug ASC, r.trainno ASC
                """
            )
            for row in cur.fetchall():
                raw_slug = row["slug"] if isinstance(row, dict) else row[0]
                raw_tno = row["trainno"] if isinstance(row, dict) else row[1]
                tr_slug = _encode_path_segment(train_slug(raw_slug, raw_tno, shared=(raw_slug in shared)))
                if tr_slug:
                    entries.append((f"/railway-timetable/{tr_slug}.html", "weekly", "0.8"))

        return _dedupe_entries(entries)

    @classmethod
    def get_hotels_urls(cls) -> List[UrlEntry]:
        entries: List[UrlEntry] = [
            ("/hotels-india/", "daily", "1.0"),
            ("/hotels.html", "daily", "0.9"),
        ]
        with get_db_connection("flight_aggregator") as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT DISTINCT stateslug, cityslug, slug
                FROM hotels
                WHERE is_active = 1
                  AND stateslug IS NOT NULL AND CHAR_LENGTH(TRIM(stateslug)) > 0
                  AND cityslug IS NOT NULL AND CHAR_LENGTH(TRIM(cityslug)) > 0
                  AND slug IS NOT NULL AND CHAR_LENGTH(TRIM(slug)) > 0
                ORDER BY stateslug ASC, cityslug ASC, slug ASC
                """
            )
            seen_states = set()
            seen_cities = set()
            for row in cur.fetchall():
                if isinstance(row, dict):
                    s_raw, c_raw, h_raw = row["stateslug"], row["cityslug"], row["slug"]
                else:
                    s_raw, c_raw, h_raw = row[0], row[1], row[2]
                s_slug = _encode_path_segment(str(s_raw).lower())
                c_slug = _encode_path_segment(str(c_raw).lower())
                h_slug = _encode_path_segment(str(h_raw))
                if not (s_slug and c_slug and h_slug):
                    continue
                s_legacy = s_slug.replace("-", "")
                c_legacy = c_slug.replace("-", "")
                if s_legacy not in seen_states:
                    seen_states.add(s_legacy)
                    entries.append((f"/hotels-india/{s_legacy}", "daily", "0.9"))
                city_key = (s_legacy, c_legacy)
                if city_key not in seen_cities:
                    seen_cities.add(city_key)
                    entries.append((f"/hotels-india/{s_legacy}/{c_legacy}.html", "daily", "0.8"))
                entries.append((f"/hotels/{s_slug}/{c_slug}/{h_slug}", "weekly", "0.7"))

        logger.info(f"Built hotels sitemap with {len(entries)} URLs")
        return _dedupe_entries(entries)

    @classmethod
    def get_buses_hub_urls(cls) -> List[UrlEntry]:
        return [
            ("/buses.html", "daily", "1.0"),
            ("/city-buses.html", "daily", "1.0"),
            ("/dtc-bus-route/", "daily", "0.9"),
            ("/best-bus-route/", "daily", "0.9"),
            ("/bmtc-bus-route/", "daily", "0.9"),
            ("/mtc-bus-route/", "daily", "0.9"),
        ]

    @classmethod
    def get_city_bus_urls(cls, city_name: str, route_prefix: str) -> List[UrlEntry]:
        slugs = CityBusService.get_all_sitemap_urls(city=city_name)
        entries: List[UrlEntry] = [
            (f"/{route_prefix}/", "daily", "1.0"),
            (f"/{route_prefix}/index.html", "daily", "0.9"),
        ]
        for s in slugs:
            slug = _encode_path_segment(s.get("slug", ""))
            if slug:
                entries.append((f"/{route_prefix}/route-for-{slug}.html", "monthly", "0.8"))
        return entries
