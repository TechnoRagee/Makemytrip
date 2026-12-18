"""
Flight Schedule Service: MySQL querying for Indian commercial flights,
airport directory, city-pair schedule timetables, outbound/inbound routes,
and instant autocomplete search.
"""

import json
import re
import math
from datetime import datetime
from typing import List, Dict, Any, Optional
from flight_aggregator.core.security import dumps_safe_json_ld, escape_like_wildcards


class FlightScheduleService:
    CITY_ALIASES = {
        "bangalore": "BLR",
        "bengaluru": "BLR",
        "blr": "BLR",
        "bombay": "BOM",
        "mumbai": "BOM",
        "bom": "BOM",
        "calcutta": "CCU",
        "kolkata": "CCU",
        "ccu": "CCU",
        "madras": "MAA",
        "chennai": "MAA",
        "maa": "MAA",
        "delhi": "DEL",
        "newdelhi": "DEL",
        "del": "DEL",
        "cochin": "COK",
        "kochi": "COK",
        "cok": "COK",
        "trivandrum": "TRV",
        "thiruvananthapuram": "TRV",
        "trv": "TRV",
        "poona": "PNQ",
        "pune": "PNQ",
        "pnq": "PNQ",
        "baroda": "BDQ",
        "vadodara": "BDQ",
        "bdq": "BDQ",
        "benares": "VNS",
        "banaras": "VNS",
        "varanasi": "VNS",
        "vns": "VNS",
        "calicut": "CCJ",
        "kozhikode": "CCJ",
        "ccj": "CCJ",
        "mangalore": "IXE",
        "mangaluru": "IXE",
        "ixe": "IXE",
        "belgaum": "IXG",
        "belagavi": "IXG",
        "ixg": "IXG",
        "hubli": "HBX",
        "hubballi": "HBX",
        "hbx": "HBX",
        "pondicherry": "PNY",
        "puducherry": "PNY",
        "pny": "PNY",
        "gauhati": "GAU",
        "guwahati": "GAU",
        "gau": "GAU",
        "simla": "SLV",
        "shimla": "SLV",
        "slv": "SLV",
        "vizag": "VTZ",
        "visakhapatnam": "VTZ",
        "vtz": "VTZ",
        "trichy": "TRZ",
        "tiruchirappalli": "TRZ",
        "trz": "TRZ",
        "allahabad": "IXD",
        "prayagraj": "IXD",
        "ixd": "IXD",
        "ahmedabad": "AMD",
        "amd": "AMD",
        "aizawal": "AJL",
        "aizawl": "AJL",
        "hyderabad": "HYD",
        "hyd": "HYD",
        "goa": "GOI",
        "goi": "GOI",
        "gox": "GOX",
        "mopa": "GOX",
        "dabolim": "GOI",
        "jaipur": "JAI",
        "jai": "JAI",
        "lucknow": "LKO",
        "lko": "LKO",
        "patna": "PAT",
        "pat": "PAT",
        "srinagar": "SXR",
        "sxr": "SXR",
        "amritsar": "ATQ",
        "atq": "ATQ",
        "coimbatore": "CJB",
        "cjb": "CJB",
        "indore": "IDR",
        "idr": "IDR",
        "bhopal": "BHO",
        "bho": "BHO",
        "surat": "STV",
        "stv": "STV",
        "nagpur": "NAG",
        "nag": "NAG",
        "ranchi": "IXR",
        "ixr": "IXR",
        "bhubaneswar": "BBI",
        "bbi": "BBI",
        "raipur": "RPR",
        "rpr": "RPR",
        "bagdogra": "IXB",
        "ixb": "IXB",
        "agartala": "IXA",
        "ixa": "IXA",
        "agra": "AGR",
        "agr": "AGR",
        "dehradun": "DED",
        "ded": "DED",
        "madurai": "IXM",
        "ixm": "IXM",
        "vijayawada": "VGA",
        "vga": "VGA",
        "tirupati": "TIR",
        "tir": "TIR",
        "kanpur": "KNU",
        "knu": "KNU",
        "jodhpur": "JDH",
        "jdh": "JDH",
        "udaipur": "UDR",
        "udr": "UDR",
        "aurangabad": "IXU",
        "ixu": "IXU",
    }

    @staticmethod
    def calculate_distance(lat1: Optional[float], lon1: Optional[float], lat2: Optional[float], lon2: Optional[float]) -> float:
        """Calculate great circle distance between two coordinates in km."""
        if not lat1 or not lon1 or not lat2 or not lon2:
            return 850.0
        try:
            R = 6371.0
            phi1, phi2 = math.radians(float(lat1)), math.radians(float(lat2))
            dphi = math.radians(float(lat2) - float(lat1))
            dlambda = math.radians(float(lon2) - float(lon1))
            a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
            c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
            return float(round(R * c))
        except Exception:
            return 850.0

    @staticmethod
    def get_connection():
        from flight_aggregator.core.db_helper import get_db_connection
        return get_db_connection("flight_aggregator")

    @staticmethod
    def clean_slug(text: str) -> str:
        """Convert 'New Delhi' or 'DEL' to clean slug 'delhi'."""
        cleaned = re.sub(r'[^a-zA-Z0-9\s-]', '', text).strip().lower()
        cleaned = re.sub(r'[\s_]+', '-', cleaned)
        return cleaned

    @classmethod
    def get_all_airports(cls) -> List[Dict[str, Any]]:
        """Return all commercial airports sorted by city name."""
        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            query = """
            SELECT id, iata_code, icao_code, name, city, country, latitude, longitude
            FROM airports
            WHERE city IS NOT NULL AND iata_code IS NOT NULL
            ORDER BY city ASC
            """
            rows = cursor.execute(query).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    @classmethod
    def find_airport(cls, city_or_code: str) -> Optional[Dict[str, Any]]:
        """Find an airport by city name, IATA code, or slug."""
        if not city_or_code:
            return None
        cleaned = city_or_code.strip().replace("-", " ")
        code = city_or_code.strip().upper()
        norm_key = re.sub(r'[^a-zA-Z0-9]', '', cleaned).lower()

        airport_cols = "id, iata_code, icao_code, name, city, country, timezone, latitude, longitude, uuid, created_at, updated_at"
        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            # The columns compare case-insensitively, so no upper()/lower(), which would rule out the indexes
            # 0. Check alias dictionary first (e.g. "bangalore" -> "BLR", "bombay" -> "BOM")
            if norm_key in cls.CITY_ALIASES:
                alias_code = cls.CITY_ALIASES[norm_key]
                row = cursor.execute(f"SELECT {airport_cols} FROM airports WHERE iata_code = ?", (alias_code,)).fetchone()
                if row:
                    return dict(row)

            # 1. Exact IATA
            row = cursor.execute(f"SELECT {airport_cols} FROM airports WHERE iata_code = ?", (code,)).fetchone()
            if row:
                return dict(row)

            # 2. Exact city
            row = cursor.execute(f"SELECT {airport_cols} FROM airports WHERE city = ? ORDER BY id LIMIT 1", (cleaned,)).fetchone()
            if row:
                return dict(row)

            # 3. City contains
            row = cursor.execute(f"SELECT {airport_cols} FROM airports WHERE city LIKE ? ORDER BY length(city) ASC LIMIT 1", (f"%{cleaned}%",)).fetchone()
            if row:
                return dict(row)

            # 4. Name contains
            row = cursor.execute(f"SELECT {airport_cols} FROM airports WHERE name LIKE ? LIMIT 1", (f"%{cleaned}%",)).fetchone()
            if row:
                return dict(row)

            return None
        finally:
            conn.close()

    @classmethod
    def get_popular_routes(cls, limit: int = 40) -> List[Dict[str, Any]]:
        """Return top domestic routes with flight counts."""
        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            query = """
            SELECT 
                r.id as route_id,
                a1.city as origin_city,
                a1.iata_code as origin_iata,
                a2.city as destination_city,
                a2.iata_code as destination_iata,
                r.distance_km,
                COUNT(DISTINCT fs.flight_number) as flight_count
            FROM routes r
            JOIN airports a1 ON r.origin_airport_id = a1.id
            JOIN airports a2 ON r.destination_airport_id = a2.id
            JOIN flight_schedules fs ON fs.route_id = r.id
            GROUP BY r.id
            HAVING flight_count > 0
            ORDER BY flight_count DESC, r.distance_km ASC
            LIMIT ?
            """
            rows = cursor.execute(query, (limit,)).fetchall()
            results = []
            for r in rows:
                item = dict(r)
                item["slug"] = f"{cls.clean_slug(item['origin_city'])}-{cls.clean_slug(item['destination_city'])}"
                results.append(item)
            return results
        finally:
            conn.close()

    @classmethod
    def get_all_route_slugs(cls) -> List[Dict[str, str]]:
        """Return all available city-pair slugs for sitemap generation."""
        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            query = """
            SELECT DISTINCT
                a1.city as origin_city,
                a2.city as destination_city
            FROM routes r
            JOIN airports a1 ON r.origin_airport_id = a1.id
            JOIN airports a2 ON r.destination_airport_id = a2.id
            JOIN flight_schedules fs ON fs.route_id = r.id
            ORDER BY a1.city ASC, a2.city ASC
            """
            rows = cursor.execute(query).fetchall()
            slugs = []
            for r in rows:
                src_slug = cls.clean_slug(r["origin_city"])
                dest_slug = cls.clean_slug(r["destination_city"])
                slugs.append({
                    "slug": f"{src_slug}-{dest_slug}",
                    "origin_city": r["origin_city"],
                    "destination_city": r["destination_city"]
                })
            return slugs
        finally:
            conn.close()

    @classmethod
    def get_route_schedule(cls, source: str, destination: str) -> Optional[Dict[str, Any]]:
        """
        Fetch full timetable schedule between source and destination cities.
        Returns origin & destination airport info, distance, list of scheduled flights,
        operating days, and reverse route slug.
        """
        orig_airport = cls.find_airport(source)
        dest_airport = cls.find_airport(destination)

        if not orig_airport or not dest_airport:
            return None

        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            # A pair with no stored route still gets a page (distance only, no flights). Viewing a page
            # never writes: routes are created in the admin panel or by the collection pipeline.
            route_row = cursor.execute("""
                SELECT id, distance_km FROM routes
                WHERE origin_airport_id = ? AND destination_airport_id = ?
            """, (orig_airport["id"], dest_airport["id"])).fetchone()

            if not route_row:
                dist_km = cls.calculate_distance(
                    orig_airport.get("latitude"), orig_airport.get("longitude"),
                    dest_airport.get("latitude"), dest_airport.get("longitude")
                )
                route_id = None  # matches no flights below
                distance_km = float(dist_km)
            else:
                route_id = route_row["id"]
                distance_km = route_row["distance_km"]

            # Fetch Flights on this route
            # Query standing schedules (fast & deduplicated) enriched with representative flight metadata
            query_fs = """
            SELECT
                fs.id as flight_id,
                fs.flight_number,
                fs.scheduled_departure,
                fs.scheduled_arrival,
                fs.days_of_week,
                al.name as airline_name,
                al.iata_code as airline_code,
                al.logo_url
            FROM flight_schedules fs
            JOIN airlines al ON fs.airline_id = al.id
            WHERE fs.route_id = ?
            ORDER BY fs.scheduled_departure ASC
            """
            fs_rows = cursor.execute(query_fs, (route_id,)).fetchall()

            meta_query = """
            SELECT
                flight_number,
                MAX(duration_minutes) as duration_minutes,
                MAX(stops) as stops,
                MAX(terminal_origin) as terminal_origin,
                MAX(terminal_destination) as terminal_destination,
                MAX(flight_status) as flight_status
            FROM flights
            WHERE route_id = ?
            GROUP BY flight_number
            """
            meta_rows = cursor.execute(meta_query, (route_id,)).fetchall()
            meta_by_fno = {dict(mr)["flight_number"]: dict(mr) for mr in meta_rows}

            flights = []
            seen_flights = set()

            if fs_rows:
                for fr in fs_rows:
                    f_dict = dict(fr)
                    fno = f_dict["flight_number"]
                    dept_str = str(f_dict.get("scheduled_departure") or "")[:5]
                    dedup_key = (fno, dept_str)
                    if dedup_key in seen_flights:
                        continue
                    seen_flights.add(dedup_key)

                    arr_str = str(f_dict.get("scheduled_arrival") or "")[:5]
                    m_info = meta_by_fno.get(fno, {})
                    dur_min = m_info.get("duration_minutes")
                    if not dur_min and dept_str and arr_str:
                        try:
                            d_t = datetime.strptime(dept_str, "%H:%M")
                            a_t = datetime.strptime(arr_str, "%H:%M")
                            diff = int((a_t - d_t).total_seconds() // 60)
                            if diff <= 0:
                                diff += 1440
                            dur_min = diff
                        except Exception:
                            dur_min = 120
                    dur_min = dur_min or 120
                    h, m = divmod(int(dur_min), 60)
                    dur_str = f"{h}h {m}m" if m else f"{h}h"

                    days_raw = f_dict.get("days_of_week") or "Mon,Tue,Wed,Thu,Fri,Sat,Sun"
                    days_list = [d.strip() for d in days_raw.split(",") if d.strip()]

                    flights.append({
                        "flight_number": fno,
                        "airline_name": f_dict["airline_name"],
                        "airline_code": f_dict["airline_code"],
                        "airline_logo": f_dict["logo_url"],
                        "departure_time": dept_str,
                        "arrival_time": arr_str,
                        "duration_minutes": int(dur_min),
                        "duration_str": dur_str,
                        "stops": m_info.get("stops") or 0,
                        "terminal_origin": m_info.get("terminal_origin") or "T1",
                        "terminal_destination": m_info.get("terminal_destination") or "T2",
                        "days_of_week": days_raw,
                        "days_list": days_list,
                        "is_daily": len(days_list) >= 7,
                        "status": m_info.get("flight_status") or "Scheduled",
                    })
            else:
                query = """
                SELECT
                    MIN(f.id) as flight_id,
                    f.flight_number,
                    MIN(f.departure_time) as departure_time,
                    MIN(f.arrival_time) as arrival_time,
                    MAX(f.duration_minutes) as duration_minutes,
                    MAX(f.stops) as stops,
                    MAX(f.terminal_origin) as terminal_origin,
                    MAX(f.terminal_destination) as terminal_destination,
                    MAX(f.flight_status) as flight_status,
                    al.name as airline_name,
                    al.iata_code as airline_code,
                    al.logo_url
                FROM flights f
                JOIN airlines al ON f.airline_id = al.id
                WHERE f.route_id = ?
                GROUP BY f.flight_number, al.name, al.iata_code, al.logo_url
                ORDER BY time(MIN(f.departure_time)) ASC
                """
                for fr in cursor.execute(query, (route_id,)).fetchall():
                    f_dict = dict(fr)
                    dept_str = str(f_dict["departure_time"])[11:16]
                    arr_str = str(f_dict["arrival_time"])[11:16]
                    dur_min = f_dict.get("duration_minutes") or 120
                    h, m = divmod(int(dur_min), 60)
                    dur_str = f"{h}h {m}m" if m else f"{h}h"
                    days_raw = "Mon,Tue,Wed,Thu,Fri,Sat,Sun"
                    days_list = [d.strip() for d in days_raw.split(",")]
                    flights.append({
                        "flight_number": f_dict["flight_number"],
                        "airline_name": f_dict["airline_name"],
                        "airline_code": f_dict["airline_code"],
                        "airline_logo": f_dict["logo_url"],
                        "departure_time": dept_str,
                        "arrival_time": arr_str,
                        "duration_minutes": int(dur_min),
                        "duration_str": dur_str,
                        "stops": f_dict.get("stops") or 0,
                        "terminal_origin": f_dict.get("terminal_origin") or "T1",
                        "terminal_destination": f_dict.get("terminal_destination") or "T2",
                        "days_of_week": days_raw,
                        "days_list": days_list,
                        "is_daily": True,
                        "status": f_dict.get("flight_status") or "Scheduled",
                    })

            reverse_slug = f"{cls.clean_slug(dest_airport['city'])}-{cls.clean_slug(orig_airport['city'])}"

            return {
                "origin_airport": orig_airport,
                "destination_airport": dest_airport,
                "distance_km": distance_km,
                "flights": flights,
                "total_flights": len(flights),
                "reverse_slug": reverse_slug,
                "source_slug": cls.clean_slug(orig_airport["city"]),
                "destination_slug": cls.clean_slug(dest_airport["city"]),
            }
        finally:
            conn.close()

    @classmethod
    def generate_flight_seo_data(cls, origin_airport: Dict[str, Any], destination_airport: Dict[str, Any], distance_km: Optional[float], visible_flights: List[Dict[str, Any]], page_url: str) -> Dict[str, Any]:
        """
        Generate exact SEO metadata, H1, Intro text, FAQ Q&A, and Schema.org ItemList + FAQPage JSON-LD.
        """
        from_city = origin_airport.get("city") or "Origin"
        to_city = destination_airport.get("city") or "Destination"
        from_code = origin_airport.get("iata_code") or "ORG"
        to_code = destination_airport.get("iata_code") or "DST"
        from_airport_name = origin_airport.get("name") or f"{from_city} Airport"
        to_airport_name = destination_airport.get("name") or f"{to_city} Airport"

        n = len(visible_flights)
        n_text = "1 flight" if n == 1 else f"{n} flights"

        # Distinct airlines
        airline_names = []
        for f in visible_flights:
            al = f.get("airline_name") or f.get("airline_code")
            if al and al not in airline_names:
                airline_names.append(al)

        if not airline_names:
            airlines_str = "commercial carriers"
            airline_verb = "operate"
        elif len(airline_names) == 1:
            airlines_str = airline_names[0]
            airline_verb = "operates"
        elif len(airline_names) == 2:
            airlines_str = f"{airline_names[0]} and {airline_names[1]}"
            airline_verb = "operate"
        else:
            airlines_str = f"{', '.join(airline_names[:-1])} and {airline_names[-1]}"
            airline_verb = "operate"

        first_flight = visible_flights[0].get("flight_number") if n > 0 else ""
        first_dep = visible_flights[0].get("departure_time") if n > 0 else ""
        last_flight = visible_flights[-1].get("flight_number") if n > 0 else ""
        last_dep = visible_flights[-1].get("departure_time") if n > 0 else ""

        if len(first_dep) > 5 and ":" in first_dep:
            first_dep = first_dep[:5]
        if len(last_dep) > 5 and ":" in last_dep:
            last_dep = last_dep[:5]

        dist_str = f"{int(distance_km):,}" if distance_km else ""

        # Title: {{FROM}} to {{TO}} Flights: Schedule, Timings & Airlines
        title = f"{from_city} to {to_city} Flights: Schedule, Timings & Airlines"

        # Meta description under 155 chars: {{N_TEXT}} from {{FROM}} ({{FROM_CODE}}) to {{TO}} ({{TO_CODE}}) by {{AIRLINES}}. Check flight numbers, departure and arrival times and operating days.
        meta_desc = f"{n_text} from {from_city} ({from_code}) to {to_city} ({to_code}) by {airlines_str}. Check flight numbers, departure and arrival times and operating days."
        if len(meta_desc) > 155:
            meta_desc = f"{n_text} from {from_city} ({from_code}) to {to_city} ({to_code}) by {airlines_str}. Check flight schedules, timings and operating days."
            if len(meta_desc) > 155:
                meta_desc = meta_desc[:152] + "..."

        # H1: {{FROM}} to {{TO}} Flight Schedule: Timings, Airlines & Flight Numbers
        h1 = f"{from_city} to {to_city} Flight Schedule: Timings, Airlines & Flight Numbers"

        # Intro: There are {{N_TEXT}} from {{FROM}} ({{FROM_CODE}}) to {{TO}} ({{TO_CODE}}), operated by {{AIRLINES}}. Departures from {{FROM_AIRPORT}} run from {{FIRST_DEP}} to {{LAST_DEP}}. The distance between {{FROM}} and {{TO}} is about {{DIST}} km.
        dist_sentence = f" The distance between {from_city} and {to_city} is about {dist_str} km." if dist_str else ""
        if n > 1:
            intro = f"There are {n_text} from {from_city} ({from_code}) to {to_city} ({to_code}), operated by {airlines_str}. Departures from {from_airport_name} run from {first_dep} to {last_dep}.{dist_sentence}"
        elif n == 1:
            intro = f"The only flight from {from_city} to {to_city} is {first_flight} by {airlines_str}, departing {first_dep}.{dist_sentence}"
        else:
            intro = f"There are currently no direct scheduled flights from {from_city} ({from_code}) to {to_city} ({to_code}). Check alternative connecting routes and nearby airports.{dist_sentence}"

        # FAQ (4 questions)
        faq_items = [
            {
                "q": f"How many flights are there from {from_city} to {to_city}?",
                "a": f"There are {n_text} from {from_city} ({from_code}) to {to_city} ({to_code})."
            },
            {
                "q": f"Which airlines fly from {from_city} to {to_city}?",
                "a": f"{airlines_str} {airline_verb} flights on this route."
            }
        ]

        if n > 1:
            faq_items.append({
                "q": f"What are the first and last flights from {from_city} to {to_city}?",
                "a": f"The first flight is {first_flight} at {first_dep} and the last is {last_flight} at {last_dep}."
            })
        elif n == 1:
            faq_items.append({
                "q": f"What time is the flight from {from_city} to {to_city}?",
                "a": f"{first_flight} departs at {first_dep}."
            })
        else:
            faq_items.append({
                "q": f"Are there direct flights from {from_city} to {to_city}?",
                "a": f"There are currently no direct flights; travelers can connect via major transit hubs."
            })

        faq_items.append({
            "q": f"Which airports do {from_city} to {to_city} flights use?",
            "a": f"Flights depart from {from_airport_name} ({from_code}) and arrive at {to_airport_name} ({to_code})."
        })

        # Schema Flight Items
        item_list_elements = []
        for idx, f in enumerate(visible_flights):
            raw_fno = str(f.get("flight_number") or "")
            digits_match = re.search(r'\d+', raw_fno)
            f_digits = digits_match.group(0) if digits_match else raw_fno

            al_code = str(f.get("airline_code") or "")
            if not al_code and "-" in raw_fno:
                al_code = raw_fno.split("-")[0].strip()

            al_name = f.get("airline_name") or al_code

            item_list_elements.append({
                "@type": "ListItem",
                "position": idx + 1,
                "item": {
                    "@type": "Flight",
                    "flightNumber": f_digits,
                    "airline": {
                        "@type": "Airline",
                        "name": al_name,
                        "iataCode": al_code
                    },
                    "departureAirport": {
                        "@type": "Airport",
                        "name": from_airport_name,
                        "iataCode": from_code
                    },
                    "arrivalAirport": {
                        "@type": "Airport",
                        "name": to_airport_name,
                        "iataCode": to_code
                    }
                }
            })

        faq_main_entity = []
        for item in faq_items:
            faq_main_entity.append({
                "@type": "Question",
                "name": item["q"],
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": item["a"]
                }
            })

        today_str = datetime.now().strftime("%Y-%m-%d")

        schema_graph = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{page_url}#webpage",
                    "url": page_url,
                    "name": title,
                    "description": meta_desc,
                    "inLanguage": "en-IN",
                    "dateModified": today_str,
                    "isPartOf": { "@id": "https://www.mapsofindia.com/#website" },
                    "breadcrumb": { "@id": f"{page_url}#breadcrumb" },
                    "mainEntity": { "@id": f"{page_url}#flights" }
                },
                {
                    "@type": "BreadcrumbList",
                    "@id": f"{page_url}#breadcrumb",
                    "itemListElement": [
                        { "@type": "ListItem", "position": 1, "name": "Home", "item": "https://www.mapsofindia.com/" },
                        { "@type": "ListItem", "position": 2, "name": "Flight Schedule", "item": "https://www.mapsofindia.com/flight-schedule/" },
                        { "@type": "ListItem", "position": 3, "name": f"{from_city} to {to_city} Flights" }
                    ]
                },
                {
                    "@type": "ItemList",
                    "@id": f"{page_url}#flights",
                    "name": f"{from_city} to {to_city} flights",
                    "numberOfItems": n,
                    "itemListElement": item_list_elements
                },
                {
                    "@type": "FAQPage",
                    "@id": f"{page_url}#faq",
                    "mainEntity": faq_main_entity
                }
            ]
        }

        return {
            "seo_title": title,
            "meta_description": meta_desc,
            "h1_title": h1,
            "intro_text": intro,
            "faq_items": faq_items,
            "schema_json": dumps_safe_json_ld(schema_graph)
        }

    AIRPORT_ADDRESSES = {
        "AGR": {
            "name": "Agra Airport",
            "street": "Airport Road, Kheria",
            "locality": "Agra",
            "region": "Uttar Pradesh",
            "pin": "282008",
            "full": "Airport Road, Kheria, Agra, Uttar Pradesh 282008"
        },
        "DEL": {
            "name": "Indira Gandhi International Airport",
            "street": "Palam",
            "locality": "New Delhi",
            "region": "Delhi",
            "pin": "110037",
            "full": "Palam, New Delhi, Delhi 110037"
        },
        "BOM": {
            "name": "Chhatrapati Shivaji Maharaj International Airport",
            "street": "Sahar, Andheri East",
            "locality": "Mumbai",
            "region": "Maharashtra",
            "pin": "400099",
            "full": "Sahar, Andheri East, Mumbai, Maharashtra 400099"
        },
        "BLR": {
            "name": "Kempegowda International Airport",
            "street": "KIAL Road, Devanahalli",
            "locality": "Bengaluru",
            "region": "Karnataka",
            "pin": "560300",
            "full": "KIAL Road, Devanahalli, Bengaluru, Karnataka 560300"
        },
        "CCU": {
            "name": "Netaji Subhash Chandra Bose International Airport",
            "street": "Dum Dum",
            "locality": "Kolkata",
            "region": "West Bengal",
            "pin": "700052",
            "full": "Dum Dum, Kolkata, West Bengal 700052"
        },
        "IXA": {
            "name": "Agartala Airport",
            "street": "Usha Bazar",
            "locality": "Agartala",
            "region": "Tripura",
            "pin": "799009",
            "full": "Usha Bazar, Agartala, Tripura 799009"
        },
        "VNS": {
            "name": "Lal Bahadur Shastri Airport",
            "street": "Babatpur",
            "locality": "Varanasi",
            "region": "Uttar Pradesh",
            "pin": "221106",
            "full": "Babatpur, Varanasi, Uttar Pradesh 221106"
        }
    }

    @classmethod
    def generate_destination_hub_seo_data(cls, airport: Dict[str, Any], origin_routes: List[Dict[str, Any]], page_url: str) -> Dict[str, Any]:
        """
        Template B: Destination hub for flights-to-{destination}.html pages.
        Generates exact SEO metadata, H1, Intro text, visible FAQ, and Schema.org @graph.
        """
        to_city = airport.get("city") or "Destination"
        to_code = airport.get("iata_code") or "DST"

        addr_info = cls.AIRPORT_ADDRESSES.get(to_code, {
            "name": airport.get("name") or f"{to_city} Airport",
            "street": "Airport Road",
            "locality": to_city,
            "region": "India",
            "pin": "110001",
            "full": f"Airport Road, {to_city}"
        })
        to_airport = addr_info["name"]
        to_airport_address = addr_info["full"]
        street = addr_info["street"]
        city = addr_info["locality"]
        state = addr_info["region"]
        pin = addr_info["pin"]

        orig_cities = [r["orig_city"] for r in origin_routes if r.get("orig_city")]
        if not orig_cities:
            origin_list = "major Indian cities"
        elif len(orig_cities) == 1:
            origin_list = orig_cities[0]
        elif len(orig_cities) == 2:
            origin_list = f"{orig_cities[0]} and {orig_cities[1]}"
        else:
            origin_list = f"{', '.join(orig_cities[:-1])} and {orig_cities[-1]}"

        # Airlines operating on inbound routes
        airlines = []
        for r in origin_routes:
            for f in r.get("flights", []):
                al = f.get("airline_name") or f.get("airline_code")
                if al and al not in airlines:
                    airlines.append(al)

        has_airlines = len(airlines) > 0
        if not airlines:
            airlines_str = "commercial airlines"
            airline_verb = "operate"
        elif len(airlines) == 1:
            airlines_str = airlines[0]
            airline_verb = "operates"
        elif len(airlines) == 2:
            airlines_str = f"{airlines[0]} and {airlines[1]}"
            airline_verb = "operate"
        else:
            airlines_str = f"{', '.join(airlines[:-1])} and {airlines[-1]}"
            airline_verb = "operate"

        # Title: Flights to {{TO}}: Routes, Airlines & Schedule
        title = f"Flights to {to_city}: Routes, Airlines & Schedule"

        # Meta description: Flights to {{TO}} ({{TO_CODE}}) from {{ORIGIN_LIST}}. Check airlines, flight numbers and timings, plus {{TO_AIRPORT}} details.
        meta_desc = f"Flights to {to_city} ({to_code}) from {origin_list}. Check airlines, flight numbers and timings, plus {to_airport} details."

        # H1: Flights to {{TO}}: Routes and Flight Schedule
        h1 = f"Flights to {to_city}: Routes and Flight Schedule"

        # Intro: {{TO_AIRPORT}} ({{TO_CODE}}) has flights from {{ORIGIN_LIST}}, operated by {{AIRLINES}}. Choose a route below to see flight numbers, departure and arrival times and operating days.
        if has_airlines:
            intro = f"{to_airport} ({to_code}) has flights from {origin_list}, operated by {airlines_str}. Choose a route below to see flight numbers, departure and arrival times and operating days."
        else:
            intro = f"{to_airport} ({to_code}) has flights from {origin_list}. Choose a route below to see airlines, flight numbers, departure and arrival times and operating days."

        # FAQ (4 questions)
        faq_items = [
            {
                "q": f"Which cities have flights to {to_city}?",
                "a": f"Flights to {to_city} operate from {origin_list}."
            }
        ]

        if has_airlines:
            faq_items.append({
                "q": f"Which airlines fly to {to_city}?",
                "a": f"{airlines_str} {airline_verb} flights to {to_city}."
            })

        faq_items.extend([
            {
                "q": f"What is the airport code for {to_city}?",
                "a": f"{to_airport} serves {to_city} and its IATA code is {to_code}."
            },
            {
                "q": f"Where is {to_city} airport located?",
                "a": f"{to_airport} is at {to_airport_address}."
            }
        ])

        # Schema ItemList elements (routes)
        item_list_elements = []
        for idx, r in enumerate(origin_routes):
            orig_c = r.get("orig_city") or "Origin"
            r_slug = r.get("route_slug") or f"{orig_c.lower().replace(' ', '-')}-to-{to_city.lower().replace(' ', '-')}-flights"
            route_url = f"https://www.mapsofindia.com/flight-schedule/{r_slug}.html"
            item_list_elements.append({
                "@type": "ListItem",
                "position": idx + 1,
                "name": f"{orig_c} to {to_city} flights",
                "url": route_url
            })

        faq_main_entity = []
        for item in faq_items:
            faq_main_entity.append({
                "@type": "Question",
                "name": item["q"],
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": item["a"]
                }
            })

        today_str = datetime.now().strftime("%Y-%m-%d")

        schema_graph = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebPage",
                    "@id": f"{page_url}#webpage",
                    "url": page_url,
                    "name": title,
                    "description": meta_desc,
                    "inLanguage": "en-IN",
                    "dateModified": today_str,
                    "isPartOf": { "@id": "https://www.mapsofindia.com/#website" },
                    "breadcrumb": { "@id": f"{page_url}#breadcrumb" },
                    "about": { "@id": f"{page_url}#airport" },
                    "mainEntity": { "@id": f"{page_url}#routes" }
                },
                {
                    "@type": "BreadcrumbList",
                    "@id": f"{page_url}#breadcrumb",
                    "itemListElement": [
                        { "@type": "ListItem", "position": 1, "name": "Home", "item": "https://www.mapsofindia.com/" },
                        { "@type": "ListItem", "position": 2, "name": "Flight Schedule", "item": "https://www.mapsofindia.com/flight-schedule/" },
                        { "@type": "ListItem", "position": 3, "name": f"Flights to {to_city}" }
                    ]
                },
                {
                    "@type": "Airport",
                    "@id": f"{page_url}#airport",
                    "name": to_airport,
                    "iataCode": to_code,
                    "address": {
                        "@type": "PostalAddress",
                        "streetAddress": street,
                        "addressLocality": city,
                        "addressRegion": state,
                        "postalCode": pin,
                        "addressCountry": "IN"
                    }
                },
                {
                    "@type": "ItemList",
                    "@id": f"{page_url}#routes",
                    "name": f"Flights to {to_city}",
                    "numberOfItems": len(origin_routes),
                    "itemListElement": item_list_elements
                },
                {
                    "@type": "FAQPage",
                    "@id": f"{page_url}#faq",
                    "mainEntity": faq_main_entity
                }
            ]
        }

        return {
            "seo_title": title,
            "meta_description": meta_desc,
            "h1_title": h1,
            "intro_text": intro,
            "faq_items": faq_items,
            "schema_json": dumps_safe_json_ld(schema_graph)
        }

    @classmethod
    def get_flights_from_city(cls, city: str) -> Optional[Dict[str, Any]]:
        """Return all scheduled flights originating from a specific city."""
        airport = cls.find_airport(city)
        if not airport:
            return None

        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            query = """
            SELECT
                r.id as route_id,
                a2.city as dest_city,
                a2.iata_code as dest_iata,
                a2.name as dest_airport_name,
                r.distance_km,
                fs.flight_number,
                al.name as airline_name,
                al.iata_code as airline_code,
                fs.days_of_week,
                fs.scheduled_departure,
                fs.scheduled_arrival
            FROM routes r
            JOIN airports a2 ON r.destination_airport_id = a2.id
            JOIN flight_schedules fs ON fs.route_id = r.id
            JOIN airlines al ON fs.airline_id = al.id
            WHERE r.origin_airport_id = ?
            ORDER BY a2.city ASC, fs.scheduled_departure ASC
            """
            rows = cursor.execute(query, (airport["id"],)).fetchall()

            destinations = {}
            seen_city_flights = set()
            total_unique = 0
            for r in rows:
                c = r["dest_city"]
                dept_str = str(r["scheduled_departure"] or "")[:5]
                arr_str = str(r["scheduled_arrival"] or "")[:5]
                dedup_k = (r["route_id"], r["flight_number"], dept_str)
                if dedup_k in seen_city_flights:
                    continue
                seen_city_flights.add(dedup_k)

                if c not in destinations:
                    destinations[c] = {
                        "dest_city": c,
                        "dest_iata": r["dest_iata"],
                        "dest_airport_name": r["dest_airport_name"],
                        "distance_km": r["distance_km"],
                        "route_slug": f"{cls.clean_slug(airport['city'])}-{cls.clean_slug(c)}",
                        "flights": []
                    }

                dur_min = 120
                if dept_str and arr_str:
                    try:
                        d_t = datetime.strptime(dept_str, "%H:%M")
                        a_t = datetime.strptime(arr_str, "%H:%M")
                        diff = int((a_t - d_t).total_seconds() // 60)
                        if diff <= 0:
                            diff += 1440
                        dur_min = diff
                    except Exception:
                        pass
                h, m = divmod(dur_min, 60)

                destinations[c]["flights"].append({
                    "flight_number": r["flight_number"],
                    "airline_name": r["airline_name"],
                    "airline_code": r["airline_code"],
                    "departure_time": dept_str,
                    "arrival_time": arr_str,
                    "duration_str": f"{h}h {m}m" if m else f"{h}h",
                    "days_of_week": r["days_of_week"] or "Daily"
                })
                total_unique += 1

            return {
                "airport": airport,
                "city": airport["city"],
                "destinations": list(destinations.values()),
                "total_destinations": len(destinations),
                "total_flights": total_unique,
                "source_slug": cls.clean_slug(airport["city"]),
            }
        finally:
            conn.close()

    @classmethod
    def get_flights_to_city(cls, city: str) -> Optional[Dict[str, Any]]:
        """Return all scheduled flights arriving at a specific city."""
        airport = cls.find_airport(city)
        if not airport:
            return None

        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            query = """
            SELECT
                r.id as route_id,
                a1.city as orig_city,
                a1.iata_code as orig_iata,
                a1.name as orig_airport_name,
                r.distance_km,
                fs.flight_number,
                al.name as airline_name,
                al.iata_code as airline_code,
                fs.days_of_week,
                fs.scheduled_departure,
                fs.scheduled_arrival
            FROM routes r
            JOIN airports a1 ON r.origin_airport_id = a1.id
            JOIN flight_schedules fs ON fs.route_id = r.id
            JOIN airlines al ON fs.airline_id = al.id
            WHERE r.destination_airport_id = ?
            ORDER BY a1.city ASC, fs.scheduled_departure ASC
            """
            rows = cursor.execute(query, (airport["id"],)).fetchall()

            origins = {}
            seen_city_flights = set()
            total_unique = 0
            for r in rows:
                c = r["orig_city"]
                dept_str = str(r["scheduled_departure"] or "")[:5]
                arr_str = str(r["scheduled_arrival"] or "")[:5]
                dedup_k = (r["route_id"], r["flight_number"], dept_str)
                if dedup_k in seen_city_flights:
                    continue
                seen_city_flights.add(dedup_k)

                if c not in origins:
                    origins[c] = {
                        "orig_city": c,
                        "orig_iata": r["orig_iata"],
                        "orig_airport_name": r["orig_airport_name"],
                        "distance_km": r["distance_km"],
                        "route_slug": f"{cls.clean_slug(c)}-{cls.clean_slug(airport['city'])}",
                        "flights": []
                    }

                dur_min = 120
                if dept_str and arr_str:
                    try:
                        d_t = datetime.strptime(dept_str, "%H:%M")
                        a_t = datetime.strptime(arr_str, "%H:%M")
                        diff = int((a_t - d_t).total_seconds() // 60)
                        if diff <= 0:
                            diff += 1440
                        dur_min = diff
                    except Exception:
                        pass
                h, m = divmod(dur_min, 60)

                origins[c]["flights"].append({
                    "flight_number": r["flight_number"],
                    "airline_name": r["airline_name"],
                    "airline_code": r["airline_code"],
                    "departure_time": dept_str,
                    "arrival_time": arr_str,
                    "duration_str": f"{h}h {m}m" if m else f"{h}h",
                    "days_of_week": r["days_of_week"] or "Daily"
                })
                total_unique += 1

            return {
                "airport": airport,
                "city": airport["city"],
                "origins": list(origins.values()),
                "total_origins": len(origins),
                "total_flights": total_unique,
                "destination_slug": cls.clean_slug(airport["city"]),
            }
        finally:
            conn.close()

    @classmethod
    def autocomplete_airports(cls, query: str, limit: int = 10) -> List[Dict[str, str]]:
        """Instant autocomplete by city name, airport name, or IATA code, including common aliases."""
        if not query or len(query.strip()) < 1:
            return []
        esc_q = escape_like_wildcards(query).lower()
        q = f"%{esc_q}%"
        norm_q = re.sub(r'[^a-zA-Z0-9]', '', query).lower()

        # Find matching IATA codes from aliases
        alias_iatas = []
        if norm_q:
            for alias_name, iata in cls.CITY_ALIASES.items():
                if alias_name.startswith(norm_q) or norm_q in alias_name:
                    if iata not in alias_iatas:
                        alias_iatas.append(iata)

        conn = cls.get_connection()
        try:
            cursor = conn.cursor()
            rows = cursor.execute("""
                SELECT city, iata_code, name
                FROM airports
                WHERE city LIKE ? ESCAPE '!' OR iata_code LIKE ? ESCAPE '!' OR name LIKE ? ESCAPE '!'
                ORDER BY 
                    CASE WHEN iata_code = ? THEN 1
                         WHEN city LIKE ? ESCAPE '!' THEN 2
                         ELSE 3 END,
                    city ASC
                LIMIT ?
            """, (q, q, q, query.strip().lower(), f"{esc_q}%", limit)).fetchall()

            results = []
            seen_iatas = set()

            # Include exact alias matches at top (e.g., "bangalore" -> BLR)
            if alias_iatas:
                placeholders = ",".join(["?"] * len(alias_iatas))
                alias_rows = cursor.execute(f"""
                    SELECT city, iata_code, name FROM airports WHERE iata_code IN ({placeholders})
                """, alias_iatas).fetchall()
                for r in alias_rows:
                    if r["iata_code"] not in seen_iatas:
                        seen_iatas.add(r["iata_code"])
                        results.append({
                            "city": r["city"],
                            "iata": r["iata_code"],
                            "name": r["name"],
                            "slug": cls.clean_slug(r["city"]),
                            "label": f"{r['city']} ({r['iata_code']}) - {r['name']}"
                        })

            for r in rows:
                if r["iata_code"] not in seen_iatas and len(results) < limit:
                    seen_iatas.add(r["iata_code"])
                    results.append({
                        "city": r["city"],
                        "iata": r["iata_code"],
                        "name": r["name"],
                        "slug": cls.clean_slug(r["city"]),
                        "label": f"{r['city']} ({r['iata_code']}) - {r['name']}"
                    })

            return results
        finally:
            conn.close()
