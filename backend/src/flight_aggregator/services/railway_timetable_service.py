import json
"""
Railway Timetable Service Layer:
Provides high-performance MySQL lookups for Indian Railways train schedules,
intermediate halt itineraries, inter-station train searches, and live autocomplete.
"""

import re
from typing import Dict, List, Optional, Any
from flight_aggregator.core.security import dumps_safe_json_ld, escape_like_wildcards
from flight_aggregator.services.city_stations import CITY_STATIONS, cities_starting_with, city_key, station_named_like_a_city


def slugify(text: str) -> str:
    if not text:
        return ""
    text = text.lower().strip()
    text = re.sub(r"[\s\/\(\)\.\,]+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text.strip("-")


def calculate_duration(dep_time_str: str, arr_time_str: str, day_diff: int = 0) -> str:
    """Calculates formatted trip duration given departure and arrival time strings."""
    try:
        dep_parts = [int(p) for p in dep_time_str.split(":")[:2]]
        arr_parts = [int(p) for p in arr_time_str.split(":")[:2]]
        dep_mins = dep_parts[0] * 60 + dep_parts[1]
        arr_mins = (day_diff * 24 * 60) + (arr_parts[0] * 60 + arr_parts[1])
        if arr_mins < dep_mins:
            arr_mins += 24 * 60
        diff = arr_mins - dep_mins
        hrs = diff // 60
        mins = diff % 60
        if hrs > 0 and mins > 0:
            return f"{hrs}h {mins}m"
        elif hrs > 0:
            return f"{hrs}h"
        return f"{mins}m"
    except Exception:
        return "--"


STATION_ALIASES: Dict[str, str] = {
    # Renamed Indian Railway station codes and modern equivalents
    "PRAYAGRAJ": "ALLAHABAD JN",
    "PRYJ": "ALD",
    "VIRANGANA LAKSHMIBAI": "JHANSI JN",
    "VGLJ": "JHS",
    "AYODHYA CANTT": "FAIZABAD JN",
    "AYC": "FD",
    "RANI KAMLAPATI": "HABIBGANJ",
    "RKMP": "HBJ",
    "MUGHALSARAI": "DD UPADHYAYA JN",
    "MGS": "DDU",
}


def resolve_station_alias(text: str) -> str:
    """Translates modern renamed station names/codes to database records."""
    if not text:
        return text
    clean = text.strip().upper()
    for alias, target in STATION_ALIASES.items():
        if clean == alias:
            return target
        if f" {alias} " in f" {clean} ":
            return clean.replace(alias, target)
    return text


# The rail_time columns a train's page is built from
TRAIN_COLUMNS = (
    "trainno, trainname, traintype, origin_stationname, destination_stationname, dept_time, arrv_time, "
    "mon, tue, wed, thu, fri, sat, sun, slug, origin_slug, dest_slug"
)


def train_slug(slug: Optional[str], trainno: Any, shared: bool = False) -> str:
    """
    A train's own page address. Uses the bare stored slug when unique, and appends -{trainno}
    only when multiple trains share the same slug (71 slugs in rail_time).
    """
    number = str(trainno)
    if not slug:
        return number if number.isdigit() else ""
    if shared and number.isdigit():
        return f"{slug}-{number}"
    return slug


WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _without_repeats(rows: List[Any], key) -> List[Any]:
    """The rows in order, leaving out those that would show a visitor exactly the same again."""
    return list({key(r): r for r in reversed(rows)}.values())[::-1]


class RailwayTimetableService:
    @staticmethod
    def _get_connection():
        from flight_aggregator.core.db_helper import get_db_connection
        return get_db_connection("railway_timetable")

    @staticmethod
    def shared_slugs(conn) -> set:
        """Slugs shared by more than one distinct trainno in rail_time."""
        rows = conn.execute(
            "SELECT slug FROM rail_time WHERE slug IS NOT NULL AND CHAR_LENGTH(TRIM(slug)) > 0 "
            "GROUP BY slug HAVING COUNT(DISTINCT trainno) > 1"
        ).fetchall()
        return {r["slug"] for r in rows}

    @classmethod
    def get_premier_trains_by_category(cls) -> Dict[str, List[Dict[str, Any]]]:
        """Returns categorized trains for Rajdhani, Shatabdi, Duronto, Garib Rath, and Jan Shatabdi."""
        categories = {
            "vande_bharat": "Vande",
            "rajdhani": "Rajdhani",
            "shatabdi": "Shatabdi",
            "duronto": "Duronto",
            "garib_rath": "Garib",
            "jan_shatabdi": "Jan",
        }

        result = {}
        with cls._get_connection() as conn:
            shared = cls.shared_slugs(conn)
            for key, pattern in categories.items():
                rows = conn.execute("""
                    SELECT 
                        trainno,
                        trainname,
                        origin_stationname,
                        dept_time,
                        destination_stationname,
                        arrv_time,
                        mon, tue, wed, thu, fri, sat, sun,
                        slug
                    FROM rail_time
                    WHERE traintype LIKE ? OR trainname LIKE ?
                    ORDER BY trainno ASC
                """, (f"%{pattern}%", f"%{pattern}%")).fetchall()

                trains_list = []
                for r in rows:
                    days_active = []
                    for day_code, day_name in [
                        ("mon", "MON"), ("tue", "TUE"), ("wed", "WED"),
                        ("thu", "THU"), ("fri", "FRI"), ("sat", "SAT"), ("sun", "SUN")
                    ]:
                        if r[day_code] == "Y":
                            days_active.append(day_name)

                    trains_list.append({
                        "trainno": str(r["trainno"]),
                        "trainname": r["trainname"],
                        "origin": r["origin_stationname"],
                        "dept_time": r["dept_time"],
                        "destination": r["destination_stationname"],
                        "arrv_time": r["arrv_time"],
                        "running_days_str": ",".join(days_active) if days_active else "Daily",
                        "slug": train_slug(r["slug"], r["trainno"], shared=(r["slug"] in shared)),
                    })

                result[key] = trains_list

        return result

    @classmethod
    def get_popular_corridors(cls) -> List[Dict[str, Any]]:
        """Returns top high-frequency train corridors with count of scheduled trains."""
        with cls._get_connection() as conn:
            rows = conn.execute("""
                SELECT 
                    origin_stationname,
                    destination_stationname,
                    origin_slug,
                    dest_slug,
                    COUNT(DISTINCT trainno) as train_count,
                    MIN(dept_time) as first_dep,
                    MAX(dept_time) as last_dep
                FROM rail_time
                GROUP BY origin_slug, origin_stationname, dest_slug, origin_stationname, destination_stationname
                HAVING COUNT(DISTINCT trainno) >= 5
                ORDER BY train_count DESC, MIN(id) ASC
                LIMIT 24
            """).fetchall()

            corridors = []
            for r in rows:
                corridors.append({
                    "origin": r["origin_stationname"],
                    "destination": r["destination_stationname"],
                    "origin_slug": r["origin_slug"],
                    "dest_slug": r["dest_slug"],
                    "train_count": r["train_count"],
                    "route_url": f"/railway-timetable/trains-from-{r['origin_slug']}-to-{r['dest_slug']}.html",
                })
            return corridors

    @classmethod
    def get_all_corridors(cls) -> List[Dict[str, Any]]:
        """Return all distinct origin-destination corridor URLs for sitemap generation."""
        with cls._get_connection() as conn:
            rows = conn.execute("""
                SELECT DISTINCT origin_slug, dest_slug
                FROM rail_time
                WHERE origin_slug IS NOT NULL AND CHAR_LENGTH(TRIM(origin_slug)) > 0
                  AND dest_slug IS NOT NULL AND CHAR_LENGTH(TRIM(dest_slug)) > 0
                ORDER BY origin_slug ASC, dest_slug ASC
            """).fetchall()
            return [
                {
                    "origin_slug": r["origin_slug"],
                    "dest_slug": r["dest_slug"],
                    "route_url": f"/railway-timetable/trains-from-{r['origin_slug']}-to-{r['dest_slug']}.html",
                }
                for r in rows
            ]

    @classmethod
    def get_top_stations(cls, limit: int = 40) -> List[Dict[str, Any]]:
        """Returns major hub stations ordered by connectivity."""
        with cls._get_connection() as conn:
            rows = conn.execute("""
                SELECT stationcode, stationname, station_slug, train_count
                FROM rail_stations
                ORDER BY train_count DESC
                LIMIT ?
            """, (limit,)).fetchall()

            return [
                {
                    "code": r["stationcode"],
                    "name": r["stationname"],
                    "slug": r["station_slug"],
                    "train_count": r["train_count"],
                    "url": f"/railway-timetable/trains-to-{r['station_slug']}.html",
                }
                for r in rows
            ]

    @staticmethod
    def _find_station(conn, text: str):
        """
        The station a visitor means by a name, part of a name, or code: an exact match first, then
        names starting with the text, then names containing it; the busiest station among equals.
        ("patna" is PATNA JN, not BHAWANIPATNA.)
        """
        for wanted in dict.fromkeys([resolve_station_alias(text), text]):  # renamed stations first
            slug = slugify(wanted)
            slug = station_named_like_a_city(slug) or slug
            if not slug:
                continue
            like = escape_like_wildcards(slug)
            station = conn.execute("""
                SELECT stationcode, stationname, station_slug FROM rail_stations
                WHERE station_slug LIKE ? ESCAPE '!' OR stationcode = ?
                ORDER BY
                    CASE WHEN station_slug = ? THEN 0
                         WHEN stationcode = ? THEN 1
                         WHEN station_slug LIKE ? ESCAPE '!' THEN 2
                         ELSE 3 END,
                    train_count DESC, stationcode ASC
                LIMIT 1
            """, (f"%{like}%", wanted.strip(), slug, wanted.strip(), f"{like}%")).fetchone()
            if station:
                return station
        return None

    @classmethod
    def _find_place(cls, conn, text: str) -> Dict[str, Any]:
        """
        The stations a search text covers: every station of a multi-station city, or one station.
        {"name", "slug", "codes", "slugs", "found", "stations", "busy"}; stations is empty for one station.
        """
        slug = slugify(text)
        city = city_key(slug)
        if city:
            codes = CITY_STATIONS[city]
            stored = conn.execute(
                f"SELECT stationcode, stationname, station_slug, train_count FROM rail_stations WHERE stationcode IN ({','.join(['?'] * len(codes))}) "
                "ORDER BY train_count DESC, stationcode", codes,
            ).fetchall()
            if stored:
                return {
                    "name": f"{city.upper()} (ALL STATIONS)",
                    "slug": city,
                    "codes": [r["stationcode"] for r in stored],
                    "slugs": list(dict.fromkeys([city, *(r["station_slug"] for r in stored)])),
                    "found": True,
                    "stations": list(dict.fromkeys(r["stationname"] for r in stored)),
                    "busy": {r["stationcode"]: r["train_count"] or 0 for r in stored},
                }

        station = cls._find_station(conn, text)
        wanted = resolve_station_alias(text)
        if not station:
            return {"name": wanted.upper(), "slug": slugify(wanted), "codes": [wanted.upper()], "slugs": [slugify(wanted)],
                    "found": False, "stations": [], "busy": {}}
        # A station can have several codes (e.g. DADAR: DR and DDR). Looking them up here lets the search use
        # the slug and code indexes; rail_route.stationname has none.
        same_name = conn.execute("SELECT stationcode FROM rail_stations WHERE stationname = ?", (station["stationname"],)).fetchall()
        # The address keeps what was typed, unless that is the name of a whole city
        typed = slugify(wanted)
        own = station["station_slug"]
        return {
            "name": station["stationname"],
            "slug": f"{own}-station" if city_key(own) else typed,
            "codes": list(dict.fromkeys([station["stationcode"], *(r["stationcode"] for r in same_name)])),
            "slugs": [own],
            "found": True,
            "stations": [],
            "busy": {},
        }

    @staticmethod
    def _journey_key(row) -> tuple:
        return tuple(row.get(k) for k in ("trainno", "stop_list", "train_row_id", "from_halt", "to_halt"))

    @classmethod
    def _one_row_per_train(cls, rows: List[Any], src: Dict[str, Any], dest: Dict[str, Any]) -> tuple:
        """
        A train may stop at several stations of a city. List it once: from where it starts or to where it
        ends if that is in the city, else at the city's busiest station on its way. The other stops are
        returned per journey as names: {key: (also from, also to)}.
        """
        journeys: Dict[tuple, List[Any]] = {}
        for r in rows:
            # A single station's own stops stay separate (a train can call there twice)
            fixed = (None if src["stations"] else r.get("from_halt"), None if dest["stations"] else r.get("to_halt"))
            journeys.setdefault((r["trainno"], r.get("stop_list"), r.get("train_row_id"), *fixed), []).append(r)

        chosen, also_at = [], {}
        for same_train in journeys.values():
            first = same_train[0]

            def rank(r):
                start = -r["from_no"] if first["origin_slug"] in src["slugs"] else src["busy"].get(r["origin_code"], 0)
                end = r["to_no"] if first["dest_slug"] in dest["slugs"] else dest["busy"].get(r["dest_code"], 0)
                return (start if src["stations"] else 0, end if dest["stations"] else 0)

            best = max(same_train, key=rank) if first.get("from_no") is not None else first
            chosen.append(best)
            names = [list(dict.fromkeys(r[k] for r in same_train if r[k] != best[k])) for k in ("origin_name", "dest_name")]
            also_at[cls._journey_key(best)] = tuple(names)
        return sorted(chosen, key=lambda r: r["dept_time"] or ""), also_at

    @classmethod
    def get_trains_between_stations(cls, source: str, destination: str) -> Dict[str, Any]:
        """
        Finds all trains connecting source and destination.
        Matches direct trains as well as intermediate station boarding/deboarding.
        """
        with cls._get_connection() as conn:
            # 1. Which stations are meant: one, or all of a city's
            src = cls._find_place(conn, source)
            dest = cls._find_place(conn, destination)

            # 2. Query trains where source stop appears before destination stop.
            # Trains leaving at the same minute are ordered by halt id, so the list never reshuffles.
            query = f"""
                SELECT 
                    a.trainno,
                    t.trainname,
                    t.traintype,
                    t.id as train_row_id,
                    a.train_type as stop_list,
                    a.id as from_halt,
                    a.stationno as from_no,
                    a.stationcode as origin_code,
                    a.stationname as origin_name,
                    b.id as to_halt,
                    b.stationno as to_no,
                    b.stationcode as dest_code,
                    b.stationname as dest_name,
                    a.departuretime as dept_time,
                    b.arrivaltime as arrv_time,
                    t.mon, t.tue, t.wed, t.thu, t.fri, t.sat, t.sun,
                    t.slug, t.origin_slug, t.dest_slug,
                    (b.distance - a.distance) as distance_km,
                    (b.day - a.day) as day_diff
                FROM rail_route a
                JOIN rail_route b ON a.trainno = b.trainno AND a.train_type <=> b.train_type AND a.stationno < b.stationno
                JOIN rail_time t ON a.trainno = t.trainno
                WHERE (a.station_slug = ? OR a.stationcode IN ({",".join(["?"] * len(src["codes"]))}))
                  AND (b.station_slug = ? OR b.stationcode IN ({",".join(["?"] * len(dest["codes"]))}))
                ORDER BY a.departuretime ASC, a.id, b.id, t.id
            """

            rows = conn.execute(query, (
                src["slug"], *src["codes"],
                dest["slug"], *dest["codes"],
            )).fetchall()

            # A train imported twice joins both stop lists with both rail_time rows: keep the pairs that
            # belong together (see _timetables)
            row_ids: Dict[str, set] = {}
            for r in rows:
                row_ids.setdefault(r["trainno"], set()).add(r["train_row_id"])
            for trainno in [no for no, ids in row_ids.items() if len(ids) > 1]:
                pairs = {(t["train_type"], t["train"]["id"]) for t in cls._timetables(conn, trainno)}
                rows = [r for r in rows if r["trainno"] != trainno or (r["stop_list"], r["train_row_id"]) in pairs]

            # Some trains' stop lists lack their own first or last station. rail_time still names it: used if
            # nothing else matched, and always for a city, where other trains would hide the gap
            if not rows or src["stations"] or dest["stations"]:
                direct_rows = conn.execute(f"""
                    SELECT 
                        trainno,
                        trainname,
                        traintype,
                        origin_stationname as origin_name,
                        destination_stationname as dest_name,
                        dept_time,
                        arrv_time,
                        mon, tue, wed, thu, fri, sat, sun,
                        slug, origin_slug, dest_slug,
                        0 as distance_km,
                        0 as day_diff
                    FROM rail_time
                    WHERE origin_slug IN ({",".join(["?"] * len(src["slugs"]))}) AND dest_slug IN ({",".join(["?"] * len(dest["slugs"]))})
                    ORDER BY dept_time ASC, id ASC
                """, (*src["slugs"], *dest["slugs"])).fetchall()
                listed = {r["trainno"] for r in rows}
                rows = list(rows) + [r for r in direct_rows if r["trainno"] not in listed]

            also_at: Dict[tuple, tuple] = {}
            if src["stations"] or dest["stations"]:
                rows, also_at = cls._one_row_per_train(rows, src, dest)

            rows = _without_repeats(rows, lambda r: (
                r["trainno"], r["dept_time"], r["arrv_time"], r["distance_km"], r["day_diff"], cls._days_key(r)
            ))

            trains = []
            shared = cls.shared_slugs(conn)
            for r in rows:
                days = {
                    "mon": r["mon"] == "Y",
                    "tue": r["tue"] == "Y",
                    "wed": r["wed"] == "Y",
                    "thu": r["thu"] == "Y",
                    "fri": r["fri"] == "Y",
                    "sat": r["sat"] == "Y",
                    "sun": r["sun"] == "Y",
                }
                day_diff = r["day_diff"] if "day_diff" in r.keys() else 0
                duration = calculate_duration(r["dept_time"], r["arrv_time"], day_diff)

                trains.append({
                    "trainno": str(r["trainno"]),
                    "trainname": r["trainname"],
                    "traintype": r["traintype"] or "Express",
                    "dept_time": r["dept_time"],
                    "arrv_time": r["arrv_time"],
                    "duration": duration,
                    "distance_km": r["distance_km"] if "distance_km" in r.keys() else 0,
                    "from_station": r["origin_name"],
                    "to_station": r["dest_name"],
                    "also_from": also_at.get(cls._journey_key(r), ([], []))[0],
                    "also_to": also_at.get(cls._journey_key(r), ([], []))[1],
                    "days": days,
                    "slug": train_slug(r["slug"], r["trainno"], shared=(r["slug"] in shared)),
                    "schedule_url": f"/railway-timetable/{train_slug(r['slug'], r['trainno'], shared=(r['slug'] in shared))}.html",
                })

            return {
                "source": src["name"],
                "destination": dest["name"],
                "source_slug": src["slug"],
                "dest_slug": dest["slug"],
                "source_found": src["found"],
                "dest_found": dest["found"],
                # Names of the stations covered when a whole city was searched, else empty
                "source_stations": src["stations"],
                "dest_stations": dest["stations"],
                "train_count": len(trains),
                "trains": trains,
            }

    @classmethod
    def get_trains_to_destination(cls, destination: str) -> Dict[str, Any]:
        """Finds all origin stations and trains running to a specified destination station or city."""
        with cls._get_connection() as conn:
            place = cls._find_place(conn, destination)
            dest_name, dest_slug = place["name"], place["slug"]
            dest_code = "" if place["stations"] or not place["found"] else place["codes"][0]
            to_here = f"dest_slug IN ({','.join(['?'] * len(place['slugs']))})"
            to_here_params = tuple(place["slugs"])

            # Distinct origins running to this destination
            origins = conn.execute(f"""
                SELECT DISTINCT 
                    origin_stationname,
                    origin_slug,
                    COUNT(DISTINCT trainno) as count
                FROM rail_time
                WHERE {to_here}
                GROUP BY origin_slug, origin_stationname
                ORDER BY count DESC, MIN(id) ASC
            """, to_here_params).fetchall()

            # Train list
            trains_rows = conn.execute(f"""
                SELECT 
                    trainno, trainname, traintype, origin_stationname, dept_time,
                    destination_stationname, arrv_time, mon, tue, wed, thu, fri, sat, sun, slug
                FROM rail_time
                WHERE {to_here}
                ORDER BY dept_time ASC
                LIMIT {1000 if place["stations"] else 100}
            """, to_here_params).fetchall()

            trains_rows = _without_repeats(trains_rows, lambda r: (
                r["trainno"], r["origin_stationname"], r["dept_time"], r["arrv_time"], cls._days_key(r)
            ))

            train_list = []
            shared = cls.shared_slugs(conn)
            for r in trains_rows:
                days = {
                    "mon": r["mon"] == "Y",
                    "tue": r["tue"] == "Y",
                    "wed": r["wed"] == "Y",
                    "thu": r["thu"] == "Y",
                    "fri": r["fri"] == "Y",
                    "sat": r["sat"] == "Y",
                    "sun": r["sun"] == "Y",
                }
                train_list.append({
                    "trainno": str(r["trainno"]),
                    "trainname": r["trainname"],
                    "traintype": r["traintype"] or "Express",
                    "origin": r["origin_stationname"],
                    "destination": r["destination_stationname"],
                    "dept_time": r["dept_time"],
                    "arrv_time": r["arrv_time"],
                    "days": days,
                    "slug": train_slug(r["slug"], r["trainno"], shared=(r["slug"] in shared)),
                    "schedule_url": f"/railway-timetable/{train_slug(r['slug'], r['trainno'], shared=(r['slug'] in shared))}.html",
                })

            return {
                "destination": dest_name,
                "dest_code": dest_code,
                "dest_slug": dest_slug,
                "dest_stations": place["stations"],
                "total_trains": len(train_list),
                "origins": [
                    {
                        "origin": o["origin_stationname"],
                        "origin_slug": o["origin_slug"],
                        "count": o["count"],
                        "url": f"/railway-timetable/trains-from-{o['origin_slug']}-to-{dest_slug}.html"
                    }
                    for o in origins
                ],
                "trains": train_list
            }

    @classmethod
    def find_train_by_address(cls, address: str) -> Optional[Dict[str, Any]]:
        """
        Which train a page address means. Returns one of:
          {"trainno", "slug"}  exactly one train; slug is its own address (see train_slug)
          {"choices", "known"} several possible trains: never pick one for the visitor. known is False
                               when the address names no train and these are the trains on its route
          None                 nothing matches

        Understands today's addresses (ending in the train number), the older ones without a number,
        which up to three trains share, and a bare or leading train number.
        """
        address = address.strip().lower()
        with cls._get_connection() as conn:
            same_slug = conn.execute(
                "SELECT trainno FROM rail_time WHERE slug = ? GROUP BY trainno ORDER BY MIN(id)", (address,)
            ).fetchall()
            if len(same_slug) > 1:
                return {"known": True, "choices": cls._train_choices(conn, [r["trainno"] for r in same_slug])}

            number = re.search(r"(?:^|-)([0-9]{1,10})$", address) or re.match(r"([0-9]{1,10})-", address)
            trainno = same_slug[0]["trainno"] if same_slug else str(int(number.group(1))) if number else None
            if trainno is not None:
                row = conn.execute("SELECT trainno, slug FROM rail_time WHERE trainno = ? ORDER BY id LIMIT 1", (trainno,)).fetchone()
                if row:
                    is_shared = (len(same_slug) > 1) or (row["slug"] in cls.shared_slugs(conn))
                    return {"trainno": str(row["trainno"]), "slug": train_slug(row["slug"], row["trainno"], shared=is_shared)}

            route = re.fullmatch(r"(.+)-to-(.+)-route-of-.+", address)
            if route:
                on_route = conn.execute(
                    "SELECT trainno FROM rail_time WHERE origin_slug = ? AND dest_slug = ? GROUP BY trainno ORDER BY MIN(dept_time), MIN(id) LIMIT 30",
                    route.groups(),
                ).fetchall()
                if on_route:
                    return {"known": False, "choices": cls._train_choices(conn, [r["trainno"] for r in on_route])}
        return None

    @classmethod
    def _train_choices(cls, conn, train_numbers: List[str]) -> List[Dict[str, Any]]:
        shared = cls.shared_slugs(conn)
        choices = []
        for trainno in train_numbers:
            r = conn.execute(f"SELECT {TRAIN_COLUMNS} FROM rail_time WHERE trainno = ? ORDER BY id LIMIT 1", (trainno,)).fetchone()
            choices.append({
                "trainno": str(r["trainno"]),
                "trainname": r["trainname"],
                "origin": r["origin_stationname"],
                "destination": r["destination_stationname"],
                "dept_time": r["dept_time"],
                "arrv_time": r["arrv_time"],
                "url": f"/railway-timetable/{train_slug(r['slug'], r['trainno'], shared=(r['slug'] in shared))}.html",
            })
        return choices

    @staticmethod
    def _days_key(row) -> tuple:
        return tuple(row[d] == "Y" for d in WEEK)

    @staticmethod
    def _train_rows(conn, trainno: str) -> List[Any]:
        return conn.execute(f"SELECT id, {TRAIN_COLUMNS} FROM rail_time WHERE trainno = ? ORDER BY id", (trainno,)).fetchall()

    @classmethod
    def timetable_rows(cls, conn, trainno: str) -> List[Any]:
        """A train's rail_time rows, without one that repeats the same times and days."""
        return _without_repeats(cls._train_rows(conn, trainno), lambda r: (r["dept_time"], r["arrv_time"], cls._days_key(r)))

    @staticmethod
    def _timetables(conn, trainno: str) -> List[Dict[str, Any]]:
        """
        Every timetable stored for a train: {"train", "halts", "train_type", "matched"}. The first one is
        the main one and always belongs to the train's first rail_time row.

        Some trains were imported twice, under two train types. rail_route.train_type tells the copies
        of the stop list apart (their stops must never be mixed), and a copy belongs to the rail_time
        row with the same first departure and last arrival. A copy may be an exact repeat, a real
        second timetable, or a different route; callers drop only what looks identical.
        """
        trains = RailwayTimetableService._train_rows(conn, trainno)
        if not trains:
            return []
        rows = conn.execute("""
            SELECT stationno, stationcode, stationname, route, arrivaltime, departuretime, halttime, distance, day,
                   station_slug, train_type
            FROM rail_route
            WHERE trainno = ?
            ORDER BY stationno ASC, id ASC
        """, (trainno,)).fetchall()
        copies: Dict[Any, List[Any]] = {}
        for r in _without_repeats(rows, lambda r: tuple(r.values())):
            copies.setdefault(r["train_type"], []).append(r)

        def timetable(train, train_type, matched):
            return {"train": train, "halts": copies.get(train_type, []), "train_type": train_type, "matched": matched}

        found = [
            timetable(train, train_type, True)
            for train in trains for train_type, halts in copies.items()
            if (halts[0]["departuretime"], halts[-1]["arrivaltime"]) == (train["dept_time"], train["arrv_time"])
        ]
        used = {t["train_type"] for t in found}
        found += [timetable(trains[0], train_type, False) for train_type in copies if train_type not in used]
        if not any(t["train"] is trains[0] for t in found):
            found.append(timetable(trains[0], next(iter(copies), None), False))
        return sorted(found, key=lambda t: t["train"] is not trains[0])

    @staticmethod
    def _halts_for_page(rows: List[Any]) -> List[Dict[str, Any]]:
        halts = []
        num_halts = len(rows)
        for idx, h in enumerate(rows):
            arr = "Source" if idx == 0 else h["arrivaltime"]
            dep = "Destination" if idx == num_halts - 1 else h["departuretime"]
            halt_str = h["halttime"] if h["halttime"] and h["halttime"] != "--" else "2m"
            if idx in (0, num_halts - 1):
                halt_str = "--"

            halts.append({
                "stationno": h["stationno"],
                "code": h["stationcode"],
                "name": h["stationname"],
                "route": h["route"],
                "arr": arr,
                "dep": dep,
                "halt": halt_str,
                "distance": h["distance"],
                "day": h["day"],
                "station_slug": h["station_slug"],
            })
        return halts

    @classmethod
    def get_train_schedule(cls, trainno: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """A train and its full station-by-station itinerary. Page addresses: see find_train_by_address."""
        if not trainno:
            return None
        with cls._get_connection() as conn:
            # trainno is text: comparing it with a number would rule out its index
            number = str(int(trainno)) if trainno.isdigit() else trainno
            timetables = cls._timetables(conn, number)
            if not timetables:
                return None

            train_row = timetables[0]["train"]
            tno = str(train_row["trainno"])
            halts = cls._halts_for_page(timetables[0]["halts"])

            # The same train on other days or at other times, e.g. a seasonal timetable
            other_timetables, seen = [], {(cls._days_key(train_row), str(halts))}
            for timetable in timetables[1:]:
                other_halts = cls._halts_for_page(timetable["halts"])
                key = (cls._days_key(timetable["train"]), str(other_halts))  # what the visitor would see
                if key not in seen:
                    seen.add(key)
                    running = [d.title() for d, runs in zip(WEEK, key[0]) if runs]
                    other_timetables.append({
                        "days_text": "" if not timetable["matched"] else "Daily" if len(running) == 7 else ", ".join(running),
                        "halts": other_halts,
                    })

            days = {
                "mon": train_row["mon"] == "Y",
                "tue": train_row["tue"] == "Y",
                "wed": train_row["wed"] == "Y",
                "thu": train_row["thu"] == "Y",
                "fri": train_row["fri"] == "Y",
                "sat": train_row["sat"] == "Y",
                "sun": train_row["sun"] == "Y",
            }

            total_dist = halts[-1]["distance"] if halts else 0
            day_diff = (halts[-1]["day"] - halts[0]["day"]) if halts else 0
            duration = calculate_duration(train_row["dept_time"], train_row["arrv_time"], day_diff)

            # Helper functions for SEO and Schema.org metadata
            def clean_stn_name(name):
                title = name.title().strip()
                title = title.replace(" Jn", " Jn").replace(" T", " Terminal").replace(" Ctr", " Central")
                if "Rajendranagar" in title:
                    title = "Rajendra Nagar Terminal"
                if "Allahabad" in title:
                    title = "Prayagraj Jn"
                if "Dd Upadhyaya" in title:
                    title = "DD Upadhyaya Jn"
                return title

            from_code = halts[0]["code"] if halts else ""
            to_code = halts[-1]["code"] if halts else ""
            from_stn = clean_stn_name(halts[0]["name"]) if halts else clean_stn_name(train_row["origin_stationname"])
            to_stn = clean_stn_name(halts[-1]["name"]) if halts else clean_stn_name(train_row["destination_stationname"])

            city_map = {
                'NDLS': 'New Delhi', 'DLI': 'Delhi', 'NZM': 'Delhi', 'ANVT': 'Delhi',
                'MMCT': 'Mumbai', 'BCT': 'Mumbai', 'CSMT': 'Mumbai', 'LTT': 'Mumbai', 'BDTS': 'Mumbai',
                'SBC': 'Bengaluru', 'YPR': 'Bengaluru', 'SMVB': 'Bengaluru',
                'MAS': 'Chennai', 'MS': 'Chennai',
                'HWH': 'Kolkata', 'SDAH': 'Kolkata', 'KOAA': 'Kolkata',
                'HYB': 'Hyderabad', 'SC': 'Secunderabad', 'KCG': 'Hyderabad',
                'PNBE': 'Patna', 'RJPB': 'Patna', 'DNR': 'Patna',
                'ADI': 'Ahmedabad', 'PUNE': 'Pune', 'LKO': 'Lucknow', 'BSB': 'Varanasi',
                'CNB': 'Kanpur', 'ALD': 'Prayagraj', 'PRYJ': 'Prayagraj', 'DDU': 'DD Upadhyaya Jn'
            }

            def extract_city(code, stn_clean):
                if code in city_map:
                    return city_map[code]
                for suf in [' Terminal', ' Central', ' Jn', ' Junction', ' Cantt', ' Cantonment']:
                    if stn_clean.endswith(suf):
                        return stn_clean[:-len(suf)].strip()
                return stn_clean

            from_city = extract_city(from_code, from_stn)
            to_city = extract_city(to_code, to_stn)

            # Train type & clean display name
            raw_tname = train_row["trainname"].title().strip()
            ttype = train_row["traintype"] or "Express"
            if "Rajdhani" in raw_tname:
                ttype = "Rajdhani Express"
                tname_clean = "Rajdhani Express"
            elif "Shatabdi" in raw_tname:
                ttype = "Shatabdi Express"
                tname_clean = "Shatabdi Express"
            elif "Vande Bharat" in raw_tname:
                ttype = "Vande Bharat Express"
                tname_clean = "Vande Bharat Express"
            elif not raw_tname.endswith("Express") and not raw_tname.endswith("Mail") and not raw_tname.endswith("Special"):
                tname_clean = f"{raw_tname} Express"
            else:
                tname_clean = raw_tname

            dep_hh_mm = train_row["dept_time"][:5]
            arr_hh_mm = train_row["arrv_time"][:5]
            dist_formatted = f"{total_dist:,}"

            # Duration words (e.g. 12h 15m -> 12 hours 15 minutes)
            dur_words_list = []
            for p in duration.split():
                if p.endswith('h'):
                    dur_words_list.append(f"{p[:-1]} hours")
                elif p.endswith('m'):
                    dur_words_list.append(f"{p[:-1]} minutes")
            duration_words = " ".join(dur_words_list) if dur_words_list else duration

            # Days text
            all_days = all(days.values())
            days_text = "daily" if all_days else ", ".join([d.title() for d, v in days.items() if v])

            # Next day text
            next_day_text = ""
            if halts and halts[-1]["day"] > halts[0]["day"]:
                arr_hour = int(arr_hh_mm.split(':')[0]) if ':' in arr_hh_mm else 0
                if arr_hour < 12:
                    next_day_text = " the next morning"
                else:
                    next_day_text = " the next day"

            # Intermediate stop list
            mid_halts = halts[1:-1]
            mid_names = [clean_stn_name(h["name"]) for h in mid_halts]
            if len(mid_names) > 6:
                mid_names = mid_names[:6]
            if len(mid_names) == 1:
                stop_list = mid_names[0]
            elif len(mid_names) > 1:
                stop_list = ", ".join(mid_names[:-1]) + " and " + mid_names[-1]
            else:
                stop_list = "intermediate stations"

            to_stn_with_city = to_stn if to_city in to_stn else f"{to_stn}, {to_city}"
            to_stn_paren = to_stn if to_city in to_stn else f"{to_stn} ({to_city})"

            # Titles & Descriptions matching exact requested templates
            seo_title = f"{tno} {ttype} Timetable: {from_city} to {to_city} Route"
            meta_description = f"{tno} {tname_clean} runs {days_text} from {from_stn} ({dep_hh_mm}) to {to_stn_with_city} ({arr_hh_mm}). {dist_formatted} km in {duration}. See route, stops and halt times."
            h1_title = f"{tno} {tname_clean}: {from_stn} to {to_stn_paren} Route & Timetable"
            intro_text = f"Train {tno} is the {days_text} {tname_clean} from {from_stn} ({from_code}) to {to_stn} ({to_code}) in {to_city}. It departs at {dep_hh_mm}, arrives at {arr_hh_mm}{next_day_text}, covers {dist_formatted} km in {duration_words}, and stops at {stop_list}."

            shared = cls.shared_slugs(conn)
            own_slug = train_slug(train_row["slug"], tno, shared=(train_row["slug"] in shared))
            page_url = f"https://www.mapsofindia.com/railway-timetable/{own_slug}.html"
            route_page_url = f"https://www.mapsofindia.com/railway-timetable/trains-from-{train_row['origin_slug']}-to-{train_row['dest_slug']}.html"
            last_verified_date = "2026-11-04"

            # Schema.org JSON-LD graph matching exact prompt specification
            schema_dict = {
                "@context": "https://schema.org",
                "@graph": [
                    {
                        "@type": "WebPage",
                        "@id": f"{page_url}#webpage",
                        "url": page_url,
                        "name": seo_title,
                        "description": meta_description,
                        "inLanguage": "en-IN",
                        "dateModified": last_verified_date,
                        "isPartOf": { "@id": "https://www.mapsofindia.com/#website" },
                        "breadcrumb": { "@id": f"{page_url}#breadcrumb" },
                        "about": { "@id": f"{page_url}#trip" }
                    },
                    {
                        "@type": "BreadcrumbList",
                        "@id": f"{page_url}#breadcrumb",
                        "itemListElement": [
                            { "@type": "ListItem", "position": 1, "name": "Home", "item": "https://www.mapsofindia.com/" },
                            { "@type": "ListItem", "position": 2, "name": "Indian Railways Timetable", "item": "https://www.mapsofindia.com/railway-timetable/" },
                            { "@type": "ListItem", "position": 3, "name": f"{from_stn} to {to_stn}", "item": route_page_url },
                            { "@type": "ListItem", "position": 4, "name": f"{tno} {tname_clean}" }
                        ]
                    },
                    {
                        "@type": "TrainTrip",
                        "@id": f"{page_url}#trip",
                        "trainName": tname_clean,
                        "trainNumber": str(tno),
                        "departureStation": { "@type": "TrainStation", "name": from_stn, "branchCode": from_code },
                        "arrivalStation": { "@type": "TrainStation", "name": to_stn, "branchCode": to_code },
                        "departureTime": f"{dep_hh_mm}:00+05:30",
                        "arrivalTime": f"{arr_hh_mm}:00+05:30"
                    },
                    {
                        "@type": "FAQPage",
                        "mainEntity": [
                            {
                                "@type": "Question",
                                "name": f"What time does train {tno} leave {from_stn}?",
                                "acceptedAnswer": { "@type": "Answer", "text": f"{tname_clean} ({tno}) departs {from_stn} at {dep_hh_mm} and runs {days_text}." }
                            },
                            {
                                "@type": "Question",
                                "name": f"How long does {tno} take to reach {to_stn}?",
                                "acceptedAnswer": { "@type": "Answer", "text": f"It arrives at {to_stn_paren} at {arr_hh_mm}{next_day_text}, a journey of about {duration_words} covering {dist_formatted} km." }
                            },
                            {
                                "@type": "Question",
                                "name": f"Which stations does {tno} stop at?",
                                "acceptedAnswer": { "@type": "Answer", "text": f"{stop_list}." }
                            }
                        ]
                    }
                ]
            }
            schema_json = dumps_safe_json_ld(schema_dict)

            return {
                "trainno": tno,
                "trainname": train_row["trainname"],
                "train_name_clean": tname_clean,
                "traintype": ttype,
                "origin": train_row["origin_stationname"],
                "destination": train_row["destination_stationname"],
                "from_stn": from_stn,
                "to_stn": to_stn,
                "from_code": from_code,
                "to_code": to_code,
                "from_city": from_city,
                "to_city": to_city,
                "to_stn_paren": to_stn_paren,
                "dept_time": train_row["dept_time"],
                "arrv_time": train_row["arrv_time"],
                "dep_hh_mm": dep_hh_mm,
                "arr_hh_mm": arr_hh_mm,
                "duration": duration,
                "duration_words": duration_words,
                "total_distance_km": total_dist,
                "dist_formatted": dist_formatted,
                "days_text": days_text,
                "next_day_text": next_day_text,
                "stop_list": stop_list,
                "slug": own_slug,
                "page_url": page_url,
                "route_page_url": route_page_url,
                "seo_title": seo_title,
                "meta_description": meta_description,
                "h1_title": h1_title,
                "intro_text": intro_text,
                "schema_json": schema_json,
                "days": days,
                "halts_count": len(halts),
                "halts": halts,
                "other_timetables": other_timetables,
            }

    @classmethod
    def search_stations(cls, query: str, limit: int = 12) -> List[Dict[str, str]]:
        """Autocomplete for station name and code."""
        if not query or len(query.strip()) < 1:
            return []

        q = query.strip()
        esc_q = escape_like_wildcards(q)
        q_alias = resolve_station_alias(q)
        esc_alias = escape_like_wildcards(q_alias)
        with cls._get_connection() as conn:
            rows = conn.execute("""
                SELECT stationcode, stationname, train_count
                FROM rail_stations
                WHERE stationcode LIKE ? ESCAPE '!' OR stationname LIKE ? ESCAPE '!' OR stationcode LIKE ? ESCAPE '!' OR stationname LIKE ? ESCAPE '!'
                ORDER BY 
                    CASE WHEN stationcode = ? OR stationcode = ? THEN 0
                         WHEN stationcode LIKE ? ESCAPE '!' OR stationcode LIKE ? ESCAPE '!' THEN 1
                         WHEN stationname LIKE ? ESCAPE '!' OR stationname LIKE ? ESCAPE '!' THEN 2
                         ELSE 3 END,
                    train_count DESC
                LIMIT ?
            """, (f"{esc_q.upper()}%", f"%{esc_q}%", f"{esc_alias.upper()}%", f"%{esc_alias}%", 
                  q.upper(), q_alias.upper(),
                  f"{esc_q.upper()}%", f"{esc_alias.upper()}%",
                  f"{esc_q}%", f"{esc_alias}%", limit)).fetchall()

            cities = [
                {"code": "CITY", "name": city.upper(), "display": f"{city.upper()} - all stations", "value": city.title()}
                for city in cities_starting_with(slugify(q))
            ]
            stations = [
                {
                    "code": r["stationcode"],
                    "name": r["stationname"],
                    "display": f"{r['stationcode']} - {r['stationname']}",
                    # The search form uses the text in brackets. A bare city name would mean the whole city.
                    "value": f"{r['stationcode']} ({r['stationname']}{' STATION' if city_key(slugify(r['stationname'])) else ''})"
                }
                for r in rows
            ]
            # A code typed exactly stays first ("PUNE" is a station code and a city)
            exact = stations[:1] if stations and stations[0]["code"] == q.upper() else []
            return (exact + cities + stations[len(exact):])[:limit]

    @classmethod
    def search_trains(cls, query: str, limit: int = 12) -> List[Dict[str, str]]:
        """Autocomplete for train numbers and names."""
        if not query or len(query.strip()) < 1:
            return []

        q = query.strip()
        esc_q = escape_like_wildcards(q)
        with cls._get_connection() as conn:
            rows = conn.execute("""
                SELECT trainno, trainname, origin_stationname, destination_stationname, slug
                FROM rail_time
                WHERE trainno LIKE ? ESCAPE '!' OR trainname LIKE ? ESCAPE '!'
                ORDER BY 
                    CASE WHEN trainno = ? THEN 0
                         WHEN trainno LIKE ? ESCAPE '!' THEN 1
                         WHEN trainname LIKE ? ESCAPE '!' THEN 2
                         ELSE 3 END,
                    trainno ASC
                LIMIT ?
            """, (f"{esc_q}%", f"%{esc_q}%", q, f"{esc_q}%", f"{esc_q}%", limit * 2)).fetchall()
            rows = _without_repeats(rows, lambda r: r["trainno"])[:limit]  # both rows of a train open the same page
            shared = cls.shared_slugs(conn)

            return [
                {
                    "trainno": str(r["trainno"]),
                    "trainname": r["trainname"],
                    "display": f"{r['trainno']} - {r['trainname']} ({r['origin_stationname']} -> {r['destination_stationname']})",
                    "value": f"{r['trainno']} - {r['trainname']}",
                    "slug": train_slug(r["slug"], r["trainno"], shared=(r["slug"] in shared)),
                    "url": f"/railway-timetable/{train_slug(r['slug'], r['trainno'], shared=(r['slug'] in shared))}.html"
                }
                for r in rows
            ]
