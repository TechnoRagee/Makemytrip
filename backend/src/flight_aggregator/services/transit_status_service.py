"""
Status of a flight, train or bus.

No live source (airline feed, railway running status, bus GPS) is connected, so there is nothing to say
about position, speed, delay, gate or "on time". This service returns the stored timetable and states
that live status is unavailable. Whoever connects a verified live source fills `live` from it, and
only from it: a missing value must stay missing.
"""

import re
from typing import Any, Dict, List

from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.services.railway_timetable_service import WEEK, RailwayTimetableService, train_slug

LIVE_UNAVAILABLE = "Live status is not available. No live tracking source is connected for this service."
NOT_FOUND = "No timetable was found for this number. Live status is not available."

# Address of each city's bus pages
_BUS_PAGES = {"delhi": "dtc-bus-route", "mumbai": "best-bus-route", "bengaluru": "bmtc-bus-route", "chennai": "mtc-bus-route"}


def _hhmm(value: Any) -> str:
    return str(value or "")[:5]


class TransitStatusService:
    MODES = ("flight", "train", "citybus", "intercity")

    @classmethod
    def get_status(cls, query: str, mode: str = "auto") -> Dict[str, Any]:
        number = re.sub(r"\s+", " ", query or "").strip()
        mode = (mode or "auto").strip().lower()
        lookups = {"flight": cls._flights, "train": cls._trains, "citybus": cls._city_buses}
        scheduled: List[Dict[str, Any]] = []
        for kind in ([mode] if mode in cls.MODES else lookups):
            if number and kind in lookups:
                scheduled = lookups[kind](number)
            if scheduled:
                break
        return {
            "query": number,
            "status": "UNAVAILABLE",
            "live_available": False,
            "live": None,
            "message": LIVE_UNAVAILABLE if scheduled else NOT_FOUND,
            "scheduled": scheduled,
        }

    @staticmethod
    def _flights(number: str) -> List[Dict[str, Any]]:
        match = re.fullmatch(r"([A-Z0-9]{2})[\s-]?([0-9]{1,4})", number.upper())
        if not match:
            return []
        with get_db_connection() as conn:
            rows = conn.execute("""
                SELECT DISTINCT fs.flight_number, al.name AS airline, o.city AS o_city, o.iata_code AS o_code,
                       d.city AS d_city, d.iata_code AS d_code, fs.scheduled_departure AS dep,
                       fs.scheduled_arrival AS arr, fs.days_of_week AS days
                FROM flight_schedules fs
                JOIN airlines al ON al.id = fs.airline_id
                JOIN routes r ON r.id = fs.route_id
                JOIN airports o ON o.id = r.origin_airport_id
                JOIN airports d ON d.id = r.destination_airport_id
                WHERE fs.flight_number = ?
                ORDER BY fs.scheduled_departure, o.iata_code
                LIMIT 10
            """, ("-".join(match.groups()),)).fetchall()
        return [{
            "mode": "FLIGHT",
            "number": r["flight_number"],
            "name": r["airline"],
            "origin": f"{r['o_city']} ({r['o_code']})",
            "destination": f"{r['d_city']} ({r['d_code']})",
            "departure": _hhmm(r["dep"]),
            "arrival": _hhmm(r["arr"]),
            "days": ",".join(d.title() for d in WEEK if d.title() in (r["days"] or "")),
            "url": None,
        } for r in rows]

    @staticmethod
    def _trains(number: str) -> List[Dict[str, Any]]:
        if not re.fullmatch(r"[0-9]{3,6}", number):
            return []
        with get_db_connection() as conn:
            rows = RailwayTimetableService.timetable_rows(conn, str(int(number)))
            shared = RailwayTimetableService.shared_slugs(conn) if rows else set()
        return [{
            "mode": "TRAIN",
            "number": str(r["trainno"]),
            "name": r["trainname"],
            "origin": r["origin_stationname"],
            "destination": r["destination_stationname"],
            "departure": _hhmm(r["dept_time"]),
            "arrival": _hhmm(r["arrv_time"]),
            "days": ",".join(d.title() for d in WEEK if r[d] == "Y"),
            "url": f"/railway-timetable/{train_slug(rows[0]['slug'], r['trainno'], shared=(rows[0]['slug'] in shared))}.html",
        } for r in rows]

    @staticmethod
    def _city_buses(number: str) -> List[Dict[str, Any]]:
        with get_db_connection() as conn:
            rows = conn.execute("""
                SELECT bus_no, origin_stationname, destination_stationname, slug, city
                FROM bus_info WHERE bus_no = ? ORDER BY city, id LIMIT 10
            """, (number,)).fetchall()
        return [{
            "mode": "CITY_BUS",
            "number": r["bus_no"],
            "name": f"{r['city']} city bus",
            "origin": r["origin_stationname"],
            "destination": r["destination_stationname"],
            "departure": "",
            "arrival": "",
            "days": "",
            "url": f"/{_BUS_PAGES[r['city'].lower()]}/route-for-{r['slug']}.html" if (r["city"] or "").lower() in _BUS_PAGES else None,
        } for r in rows]
