"""
City Bus Transit Service: Multi-city MySQL querying for Delhi (DTC), Mumbai (BEST),
Bengaluru (BMTC), and Chennai (MTC) bus routes, ordered stops, Leaflet coordinates,
origin-destination transit search, and SEO slug resolution.
"""

import re
from typing import List, Dict, Any, Optional
from flight_aggregator.core.logging import logger
from flight_aggregator.core.security import escape_like_wildcards


class DTCBusService:
    _telemetry_cache: Optional[Dict[str, Dict[str, Any]]] = None

    @classmethod
    def _get_telemetry_cache(cls) -> Dict[str, Dict[str, Any]]:
        """Loads rich operational telemetry (fares, timings, frequency, slots) for routes."""
        if cls._telemetry_cache is None:
            cls._telemetry_cache = {}
            try:
                from flight_aggregator.sources.intracity_bus_extractor import IntracityBusExtractor
                for r in IntracityBusExtractor.get_all_routes():
                    city = r.get("city", "").title()
                    b_no = r.get("route_number", "").strip().upper()
                    key = f"{city}::{b_no}"
                    cls._telemetry_cache[key] = r
                    # Also index by lowercase slug
                    cls._telemetry_cache[f"{city}::{b_no.lower().replace(' ', '-')}"] = r
            except Exception as e:
                logger.warning(f"Could not preload intracity bus telemetry cache: {e}")
        return cls._telemetry_cache

    STOP_SYNONYMS = {
        "kashmere gate": ["kashmere", "isbt", "mori gate"],
        "kashmere": ["kashmere", "isbt", "mori gate"],
        "dhaula kuan": ["dhaula kuan", "dhaula khan", "arsd"],
        "dhaula": ["dhaula kuan", "dhaula khan"],
        "connaught place": ["shivaji stadium", "regal", "palika", "connaught"],
        "cp": ["shivaji stadium", "regal", "palika"],
        "new delhi": ["new delhi railway", "ndls", "ajmeri gate", "paharganj"],
        "anand vihar": ["anand vihar", "anand vihar isbt"],
        "uttam nagar": ["uttam nagar", "uttam nagar terminal"],
        "badarpur": ["badarpur", "badarpur border"],
        "dwarka": ["dwarka", "dwarka sec"],
    }

    # Stops are ordered by their published sequence; id only breaks ties / covers NULLs.
    STOP_ORDER_SQL = "bus_no, stop_seq IS NULL, stop_seq, id"

    @staticmethod
    def _bus_key(bus_no: Optional[str]) -> str:
        # Mirrors MySQL's utf8mb4_unicode_ci equality (case-insensitive, trailing spaces ignored)
        # so rows fetched in one batched IN (...) query group exactly like per-bus "bus_no = ?".
        return (bus_no or "").rstrip().lower()

    @staticmethod
    def _coord(value) -> Optional[float]:
        try:
            return float(value) if value not in (None, "") else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _stops_by_bus(cls, cursor, bus_numbers: List[str], columns: str, where_city: str = "", city_params: tuple = ()) -> Dict[str, list]:
        """One query for the stops of many buses (replaces a query per bus), grouped by bus_no."""
        grouped: Dict[str, list] = {}
        unique = list(dict.fromkeys(b for b in bus_numbers if b))
        for start in range(0, len(unique), 500):  # keep the IN list bounded
            chunk = unique[start:start + 500]
            placeholders = ",".join(["?"] * len(chunk))
            rows = cursor.execute(
                f"SELECT bus_no, {columns} FROM bus_route_info WHERE bus_no IN ({placeholders}){where_city} "
                f"ORDER BY {cls.STOP_ORDER_SQL}",
                (*chunk, *city_params),
            ).fetchall()
            for r in rows:
                grouped.setdefault(cls._bus_key(r["bus_no"]), []).append(r)
        return grouped

    @staticmethod
    def get_connection():
        from flight_aggregator.core.db_helper import get_db_connection
        return get_db_connection("dtc_bus")

    @classmethod
    def get_all_routes(cls, city: str = "Delhi", limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
        """Returns distinct bus routes for directory listings filtered by city."""
        city_title = city.title().strip()
        conn = cls.get_connection()
        try:
            query = """
            SELECT id, bus_no, origin_stationname, destination_stationname, slug, city
            FROM bus_info
            WHERE city = ?
            ORDER BY bus_no ASC
            """
            if limit is not None:
                query += f" LIMIT {int(limit)} OFFSET {int(offset)}"
            cursor = conn.cursor()
            rows = cursor.execute(query, (city_title,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    @classmethod
    def get_route_details(cls, bus_no_query: str, city: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Fetches full details for a bus route matching bus_no or slug.
        Replicates PHP logic: matches base number and retrieves all related variants & stops.
        """
        cleaned_no = bus_no_query.replace("-", " ").strip()
        base_prefix = cleaned_no.split(" ")[0] if cleaned_no else cleaned_no
        city_title = city.title().strip() if city else None

        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            
            # 1. Exact match first, or matching slug
            if city_title:
                row = cursor.execute(
                    "SELECT id, bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE city = ? AND (LOWER(bus_no) = ? OR slug = ?) LIMIT 1",
                    (city_title, cleaned_no.lower(), bus_no_query.lower())
                ).fetchone()
                if not row and base_prefix:
                    row = cursor.execute(
                        "SELECT id, bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE city = ? AND bus_no LIKE ? LIMIT 1",
                        (city_title, f"%{base_prefix}%")
                    ).fetchone()
            else:
                row = cursor.execute(
                    "SELECT id, bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE LOWER(bus_no) = ? OR slug = ? LIMIT 1",
                    (cleaned_no.lower(), bus_no_query.lower())
                ).fetchone()
                if not row and base_prefix:
                    row = cursor.execute(
                        "SELECT id, bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE bus_no LIKE ? LIMIT 1",
                        (f"%{base_prefix}%",)
                    ).fetchone()

            if not row:
                return None

            primary_bus = dict(row)
            actual_bus_no = primary_bus["bus_no"]
            route_city = primary_bus.get("city", "Delhi")

            # 2. Find all variants
            if city_title:
                variants_rows = cursor.execute(
                    "SELECT id, bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE city = ? AND bus_no LIKE ? ORDER BY bus_no ASC",
                    (route_city, f"%{base_prefix}%")
                ).fetchall()
            else:
                variants_rows = cursor.execute(
                    "SELECT id, bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE bus_no LIKE ? ORDER BY bus_no ASC",
                    (f"%{base_prefix}%",)
                ).fetchall()

            routes = []
            stops_by_bus = cls._stops_by_bus(
                cursor, [v["bus_no"] for v in variants_rows],
                "id, station_between, lat, `long`, stop_seq",
                " AND (city = ? OR city IS NULL)", (route_city,),
            )
            for v in variants_rows:
                stops_rows = stops_by_bus.get(cls._bus_key(v["bus_no"]), [])
                stops = [
                    {
                        "sequence": idx + 1,
                        "station": s["station_between"],
                        "lat": cls._coord(s["lat"]),
                        "long": cls._coord(s["long"]),
                    }
                    for idx, s in enumerate(stops_rows)
                ]
                routes.append({
                    "id": v["id"],
                    "bus_no": v["bus_no"],
                    "origin": v["origin_stationname"],
                    "destination": v["destination_stationname"],
                    "slug": v["slug"],
                    "total_stops": len(stops),
                    "stops": stops,
                })

            primary_bus["routes"] = routes
            primary_bus["base_prefix"] = base_prefix

            # 3. Attach rich operational telemetry
            cache = cls._get_telemetry_cache()
            telemetry = cache.get(f"{route_city}::{actual_bus_no.upper()}") or cache.get(f"{route_city}::{primary_bus['slug']}")
            if not telemetry and route_city == "Delhi":
                telemetry = cache.get(f"Delhi::{actual_bus_no.upper()}")

            primary_bus["telemetry"] = telemetry or {
                "first_bus_time": "05:30",
                "last_bus_time": "23:00",
                "frequency_minutes": 8,
                "fare_min": 5.0,
                "fare_max": 25.0,
                "ac_fare_min": 10.0,
                "ac_fare_max": 25.0,
                "bus_type": "CITY_COMMUTER",
                "departure_slots": "Every 8-12 mins from 05:30 to 23:00",
                "depot_name": f"{route_city} Central Depot",
            }
            return primary_bus
        finally:
            conn.close()

    @classmethod
    def _get_stop_search_tokens(cls, term: str) -> List[str]:
        t_lower = term.lower().strip()
        tokens = [t_lower]
        for key, syns in cls.STOP_SYNONYMS.items():
            if key in t_lower or t_lower in key:
                tokens.extend(syns)
        for w in re.split(r'[\s\-]+', t_lower):
            w = w.strip()
            if len(w) > 3 and w not in ("gate", "terminal", "station", "chowk", "point", "stand"):
                tokens.append(w)
        seen = set()
        deduped = []
        for tok in tokens:
            if tok and tok not in seen:
                seen.add(tok)
                deduped.append(tok)
        return deduped

    @classmethod
    def find_buses_between(cls, source: str, destination: str, city: Optional[str] = None) -> Dict[str, Any]:
        """
        Finds buses passing through both source and destination stops.
        Highlights stops between origin and destination.
        """
        src_clean = source.replace("-", " ").strip()
        dest_clean = destination.replace("-", " ").strip()
        city_title = city.title().strip() if city else None

        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            
            src_tokens = cls._get_stop_search_tokens(src_clean)
            dest_tokens = cls._get_stop_search_tokens(dest_clean)

            # 1. Find all buses that stop at source
            src_buses_set = set()
            for tok in src_tokens:
                if city_title:
                    rows = cursor.execute(
                        "SELECT DISTINCT bus_no FROM bus_route_info WHERE city = ? AND (LOWER(station_between) = ? OR station_between LIKE ?)",
                        (city_title, tok, f"%{tok}%")
                    ).fetchall()
                    src_buses_set.update(r[0] for r in rows)
                    info_rows = cursor.execute(
                        "SELECT DISTINCT bus_no FROM bus_info WHERE city = ? AND (LOWER(origin_stationname) LIKE ? OR LOWER(destination_stationname) LIKE ?)",
                        (city_title, f"%{tok}%", f"%{tok}%")
                    ).fetchall()
                    src_buses_set.update(r[0] for r in info_rows)
                else:
                    rows = cursor.execute(
                        "SELECT DISTINCT bus_no FROM bus_route_info WHERE LOWER(station_between) = ? OR station_between LIKE ?",
                        (tok, f"%{tok}%")
                    ).fetchall()
                    src_buses_set.update(r[0] for r in rows)
                    info_rows = cursor.execute(
                        "SELECT DISTINCT bus_no FROM bus_info WHERE LOWER(origin_stationname) LIKE ? OR LOWER(destination_stationname) LIKE ?",
                        (f"%{tok}%", f"%{tok}%")
                    ).fetchall()
                    src_buses_set.update(r[0] for r in info_rows)

            src_buses = list(src_buses_set)

            if not src_buses:
                return {
                    "source": src_clean.title(),
                    "destination": dest_clean.title(),
                    "matching_buses": [],
                    "total_buses": 0,
                }

            # 2. Filter for buses that also stop at destination
            placeholders = ",".join(["?"] * len(src_buses))
            matching_bus_set = set()
            for tok in dest_tokens:
                if city_title:
                    rows = cursor.execute(
                        f"SELECT DISTINCT bus_no FROM bus_route_info WHERE city = ? AND bus_no IN ({placeholders}) AND (LOWER(station_between) = ? OR station_between LIKE ?)",
                        (city_title, *src_buses, tok, f"%{tok}%")
                    ).fetchall()
                    matching_bus_set.update(r[0] for r in rows)
                    info_rows = cursor.execute(
                        f"SELECT DISTINCT bus_no FROM bus_info WHERE city = ? AND bus_no IN ({placeholders}) AND (LOWER(origin_stationname) LIKE ? OR LOWER(destination_stationname) LIKE ?)",
                        (city_title, *src_buses, f"%{tok}%", f"%{tok}%")
                    ).fetchall()
                    matching_bus_set.update(r[0] for r in info_rows)
                else:
                    rows = cursor.execute(
                        f"SELECT DISTINCT bus_no FROM bus_route_info WHERE bus_no IN ({placeholders}) AND (LOWER(station_between) = ? OR station_between LIKE ?)",
                        (*src_buses, tok, f"%{tok}%")
                    ).fetchall()
                    matching_bus_set.update(r[0] for r in rows)
                    info_rows = cursor.execute(
                        f"SELECT DISTINCT bus_no FROM bus_info WHERE bus_no IN ({placeholders}) AND (LOWER(origin_stationname) LIKE ? OR LOWER(destination_stationname) LIKE ?)",
                        (*src_buses, f"%{tok}%", f"%{tok}%")
                    ).fetchall()
                    matching_bus_set.update(r[0] for r in info_rows)

            matching_bus_numbers = sorted(list(matching_bus_set))

            # Batched lookups (was 2 queries per matching bus).
            info_by_bus: Dict[str, Any] = {}
            for start in range(0, len(matching_bus_numbers), 500):
                chunk = matching_bus_numbers[start:start + 500]
                if not chunk:
                    continue
                ph = ",".join(["?"] * len(chunk))
                if city_title:
                    info_rows = cursor.execute(
                        f"SELECT id, bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE city = ? AND bus_no IN ({ph}) ORDER BY id",
                        (city_title, *chunk),
                    ).fetchall()
                else:
                    info_rows = cursor.execute(
                        f"SELECT id, bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE bus_no IN ({ph}) ORDER BY id",
                        tuple(chunk),
                    ).fetchall()
                for r in info_rows:
                    info_by_bus.setdefault(cls._bus_key(r["bus_no"]), r)  # first row per bus, like LIMIT 1
            if city_title:
                stops_by_bus = cls._stops_by_bus(cursor, matching_bus_numbers, "id, station_between, stop_seq", " AND city = ?", (city_title,))
            else:
                stops_by_bus = cls._stops_by_bus(cursor, matching_bus_numbers, "id, station_between, stop_seq")

            results = []
            for b_no in matching_bus_numbers:
                info_row = info_by_bus.get(cls._bus_key(b_no))
                origin_station = info_row["origin_stationname"] if info_row else ""
                dest_station = info_row["destination_stationname"] if info_row else ""
                slug = info_row["slug"] if info_row else b_no.lower().replace(" ", "-")

                # All stops for this bus, in published stop order
                stops_rows = stops_by_bus.get(cls._bus_key(b_no), [])

                formatted_stops = []
                for s in stops_rows:
                    st_name = s["station_between"]
                    is_src = (src_clean.lower() in st_name.lower())
                    is_dest = (dest_clean.lower() in st_name.lower())
                    formatted_stops.append({
                        "station": st_name,
                        "is_source": is_src,
                        "is_destination": is_dest,
                    })

                results.append({
                    "bus_no": b_no,
                    "slug": slug,
                    "origin": origin_station,
                    "destination": dest_station,
                    "stops": formatted_stops,
                    "total_stops": len(formatted_stops),
                })

            return {
                "source": src_clean.title(),
                "destination": dest_clean.title(),
                "matching_buses": results,
                "total_buses": len(results),
            }
        finally:
            conn.close()

    @classmethod
    def autocomplete_stops(cls, prefix: str, city: Optional[str] = None, limit: int = 8) -> List[str]:
        """Provides instant stop suggestions for autocomplete."""
        cleaned = escape_like_wildcards(prefix)
        if not cleaned:
            return []
        city_title = city.title().strip() if city else None
        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            if city_title:
                rows = cursor.execute(
                    "SELECT DISTINCT station_between FROM bus_route_info WHERE city = ? AND station_between LIKE ? ESCAPE '!' ORDER BY station_between ASC LIMIT ?",
                    (city_title, f"%{cleaned}%", limit)
                ).fetchall()
            else:
                rows = cursor.execute(
                    "SELECT DISTINCT station_between FROM bus_route_info WHERE station_between LIKE ? ESCAPE '!' ORDER BY station_between ASC LIMIT ?",
                    (f"%{cleaned}%", limit)
                ).fetchall()
            return [r[0] for r in rows]
        finally:
            conn.close()

    @classmethod
    def autocomplete_buses(cls, prefix: str, city: Optional[str] = None, limit: int = 8) -> List[Dict[str, str]]:
        """Provides instant bus number suggestions."""
        cleaned = escape_like_wildcards(prefix)
        if not cleaned:
            return []
        city_title = city.title().strip() if city else None
        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            if city_title:
                rows = cursor.execute(
                    "SELECT bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE city = ? AND bus_no LIKE ? ESCAPE '!' ORDER BY bus_no ASC LIMIT ?",
                    (city_title, f"%{cleaned}%", limit)
                ).fetchall()
            else:
                rows = cursor.execute(
                    "SELECT bus_no, origin_stationname, destination_stationname, slug, city FROM bus_info WHERE bus_no LIKE ? ESCAPE '!' ORDER BY bus_no ASC LIMIT ?",
                    (f"%{cleaned}%", limit)
                ).fetchall()
            return [
                {
                    "bus_no": r["bus_no"],
                    "origin": r["origin_stationname"],
                    "destination": r["destination_stationname"],
                    "slug": r["slug"],
                    "city": r["city"],
                }
                for r in rows
            ]
        finally:
            conn.close()

    @classmethod
    def get_all_sitemap_urls(cls, city: Optional[str] = None) -> List[Dict[str, str]]:
        """Returns all routes for sitemap XML generation."""
        city_title = city.title().strip() if city else None
        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            if city_title:
                rows = cursor.execute(
                    "SELECT DISTINCT slug FROM bus_info WHERE city = ? ORDER BY slug ASC",
                    (city_title,)
                ).fetchall()
            else:
                rows = cursor.execute(
                    "SELECT DISTINCT slug FROM bus_info ORDER BY slug ASC"
                ).fetchall()
            return [{"slug": r["slug"]} for r in rows]
        finally:
            conn.close()


# Alias for multi-city use
CityBusService = DTCBusService
