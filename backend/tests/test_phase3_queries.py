"""
Phase 3 query rewrites: each is compared with the query it replaced, on real (mirrored) data.
The old SQL is kept here as the reference.
"""

import random

import pytest

from flight_aggregator.core.db_helper import MySQLCursorWrapper, get_db_connection

SPECIAL = ["", " ", "%", "_", "'", '"', "\\", "!", "?", "%s", "a'b", "' OR 1=1 -- ", "दिल्ली", "zzzz", "x" * 300]


def rows(sql, params=None):
    with get_db_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


@pytest.fixture
def queries(monkeypatch):
    seen = []
    original = MySQLCursorWrapper.execute

    def _record(self, query, params=None):
        seen.append((" ".join(query.split()), params))
        return original(self, query, params)

    monkeypatch.setattr(MySQLCursorWrapper, "execute", _record)
    return seen


# --------------------------------------------------------------------------- #
# Railway: trains between two stations
# --------------------------------------------------------------------------- #
from flight_aggregator.services import railway_timetable_service as rail  # noqa: E402
from flight_aggregator.services.city_stations import city_key  # noqa: E402

OLD_RAIL_SQL = """
    SELECT a.trainno, t.slug, t.trainname, a.departuretime AS dept_time, b.arrivaltime AS arrv_time,
           (b.distance - a.distance) AS distance_km
    FROM rail_route a
    JOIN rail_route b ON a.trainno = b.trainno AND a.stationno < b.stationno
    JOIN rail_time t ON CAST(a.trainno AS SIGNED) = CAST(t.trainno AS SIGNED)
    WHERE (a.station_slug = ? OR a.stationcode = ? OR a.stationname = ?)
      AND (b.station_slug = ? OR b.stationcode = ? OR b.stationname = ?)
"""


def _station(text):
    clean = rail.resolve_station_alias(text)
    with get_db_connection() as conn:
        found = rail.RailwayTimetableService._find_station(conn, text)  # its own tests: test_station_matching.py
    code, name = (found["stationcode"], found["stationname"]) if found else (clean.upper(), clean.upper())
    return rail.slugify(clean), code, name


def _key(t):
    number = str(t["trainno"])
    # page addresses have since gained the train number; the old SQL returns the stored slug
    return (t["dept_time"], number, t["slug"].removesuffix(f"-{number}"), t["trainname"], t["arrv_time"], t["distance_km"])


def _station_pairs():
    top = [r["station_slug"] for r in rows("SELECT station_slug FROM rail_stations ORDER BY train_count DESC, stationcode LIMIT 50")]
    rng = random.Random(3)
    return [tuple(rng.sample(top, 2)) for _ in range(40)]


def _imported_twice():
    """The old query combined the two stop lists of these trains; see test_repeated_trains.py."""
    return {r["t"] for r in rows("SELECT DISTINCT trainno AS t FROM rail_route GROUP BY trainno, stationno HAVING COUNT(*) > 1")}


def test_rail_same_trains_as_the_old_query():
    twice = _imported_twice()
    # two-code stations, codes, names, renamed stations, lower case, partial names
    pairs = _station_pairs() + [
        ("DR", "KYN"), ("DDR", "KYN"), ("dadar", "pune-jn"), ("DADAR", "PUNE JN"), ("sabarmati-jn", "surat"),
        ("NAGARI", "chennai-central"), ("raghunathpur", "patna-jn"), ("prayagraj", "new-delhi"), ("PRYJ", "NDLS"),
        ("ndls", "hwh"), ("new delhi", "howrah"), ("delhi", "mumbai"), ("new-delhi", "new-delhi"),
    ]
    # a city name now covers all its stations: test_city_search.py
    pairs = [p for p in pairs if not any(city_key(rail.slugify(text)) for text in p)]
    assert len(pairs) > 25
    found = 0
    for src, dst in pairs:
        old = [r for r in rows(OLD_RAIL_SQL, (*_station(src), *_station(dst))) if r["trainno"] not in twice]
        if not old:
            continue
        new = [t for t in rail.RailwayTimetableService.get_trains_between_stations(src, dst)["trains"] if t["trainno"] not in twice]
        assert sorted(map(_key, new)) == sorted(map(_key, old)), (src, dst)
        assert [t["dept_time"] for t in new] == sorted(t["dept_time"] for t in old)
        found += len(new)
    assert found > 200


@pytest.mark.parametrize("text", SPECIAL)
def test_rail_special_and_unknown_input(text):
    for src, dst in ((text, "new-delhi"), ("new-delhi", text)):
        data = rail.RailwayTimetableService.get_trains_between_stations(src, dst)
        old = rows(OLD_RAIL_SQL, (*_station(src), *_station(dst)))
        if old:
            assert sorted(map(_key, data["trains"])) == sorted(map(_key, old))
        assert data["train_count"] == len(data["trains"])


def test_rail_uses_indexes(queries):
    rail.RailwayTimetableService.get_trains_between_stations("new-delhi", "howrah-jn")
    sql, params = next(q for q in queries if "JOIN rail_route b" in q[0])
    assert len(queries) == 5
    plan = rows("EXPLAIN " + sql, params)
    assert all(p["type"] != "ALL" for p in plan), plan


# --------------------------------------------------------------------------- #
# City buses: buses between two stops
# --------------------------------------------------------------------------- #
from flight_aggregator.services.dtc_bus_service import DTCBusService  # noqa: E402


def _old_buses(source, destination, city):
    """The replaced per-token queries."""
    where, args = ("city = ? AND ", (city,)) if city else ("", ())

    def buses(tokens, limit_to=None):
        extra, ids = (f"bus_no IN ({','.join('?' * len(limit_to))}) AND ", tuple(limit_to)) if limit_to is not None else ("", ())
        out = set()
        for tok in tokens:
            like = f"%{tok}%"
            for r in rows(f"SELECT DISTINCT bus_no FROM bus_route_info WHERE {where}{extra}(LOWER(station_between) = ? OR station_between LIKE ?)",
                          (*args, *ids, tok, like)):
                out.add(r["bus_no"])
            for r in rows(f"SELECT DISTINCT bus_no FROM bus_info WHERE {where}{extra}(LOWER(origin_stationname) LIKE ? OR LOWER(destination_stationname) LIKE ?)",
                          (*args, *ids, like, like)):
                out.add(r["bus_no"])
        return out

    tokens = DTCBusService._get_stop_search_tokens
    src = buses(tokens(source.replace("-", " ").strip()))
    return sorted(buses(tokens(destination.replace("-", " ").strip()), sorted(src))) if src else []


def _stop_pairs():
    rng = random.Random(5)
    pairs = [("dhaula-kuan", "kashmere-gate", "Delhi"), ("new-delhi", "uttam-nagar", "Delhi"), ("cp", "badarpur", "Delhi"),
             ("Dwarka", "ANAND VIHAR", "delhi"), ("a", "b", "Chennai"), ("dadar", "colaba", None), ("dadar", "zzzz", "Mumbai")]
    for city in ("Delhi", "Mumbai", "Bengaluru", "Chennai"):
        stops = [r["s"] for r in rows("SELECT DISTINCT station_between AS s FROM bus_route_info WHERE city = ? ORDER BY s", (city,))]
        pairs += [(*rng.sample(stops, 2), city) for _ in range(12)]
        ends = rows("SELECT origin_stationname AS a, destination_stationname AS b FROM bus_info WHERE city = ? ORDER BY id LIMIT 3", (city,))
        pairs += [(r["a"], r["b"], city) for r in ends]
    return pairs


def test_bus_same_buses_as_the_old_queries():
    total = 0
    for source, destination, city in _stop_pairs():
        result = DTCBusService.find_buses_between(source, destination, city)
        new = [b["bus_no"] for b in result["matching_buses"]]
        assert new == _old_buses(source, destination, city.title() if city else None), (source, destination, city)
        assert result["total_buses"] == len(new)
        total += len(new)
    assert total > 100


@pytest.mark.parametrize("text", SPECIAL)
def test_bus_special_and_unknown_input(text):
    for source, destination in ((text, "kashmere gate"), ("kashmere gate", text)):
        result = DTCBusService.find_buses_between(source, destination, "Delhi")
        assert [b["bus_no"] for b in result["matching_buses"]] == _old_buses(source, destination, "Delhi")
        assert set(result) == {"source", "destination", "matching_buses", "total_buses"}


def test_bus_search_takes_four_queries(queries):
    DTCBusService.find_buses_between("new-delhi", "uttam-nagar", "Delhi")
    assert len(queries) == 4


# --------------------------------------------------------------------------- #
# Hotels: state list and state page
# --------------------------------------------------------------------------- #
from fastapi import HTTPException  # noqa: E402

from flight_aggregator.api.routers import hotels  # noqa: E402

OLD_IN_STATE = "(stateslug = ? OR REPLACE(stateslug, '-', '') = ?) AND is_active = 1"


def _old_hub(slug):
    """State, counts, cities and featured hotels from the replaced queries; None = not found."""
    plain = slug.replace("-", "")
    found = rows(f"SELECT DISTINCT state, stateslug FROM hotels WHERE {OLD_IN_STATE} LIMIT 1", (slug, plain)) or rows(
        "SELECT DISTINCT state, stateslug FROM hotels WHERE (cityslug = ? OR REPLACE(cityslug, '-', '') = ?) AND is_active = 1 LIMIT 1",
        (slug, plain))
    if not found:
        return None
    actual = found[0]["stateslug"]
    args = (actual, actual.replace("-", ""))
    return {
        "state": found[0]["state"], "stateslug": actual,
        "total_hotels": rows(f"SELECT COUNT(*) AS n FROM hotels WHERE {OLD_IN_STATE}", args)[0]["n"],
        "cities": rows(f"SELECT city, cityslug, COUNT(*) AS hotel_count FROM hotels WHERE {OLD_IN_STATE} "
                       "GROUP BY city, cityslug ORDER BY hotel_count DESC, city ASC", args),
        "featured": [r["id"] for r in rows(
            f"SELECT id FROM hotels WHERE {OLD_IN_STATE} ORDER BY rating DESC, name ASC LIMIT 12", args)],
    }


def _new_hub(slug):
    try:
        hub = hotels._query_state_hotels_hub_sync(slug, slug)
    except HTTPException as exc:
        assert exc.status_code == 404
        return None
    if not hub["total_hotels"]:
        return None  # known state without hotels: page with the left panel only
    return {**{k: hub[k] for k in ("state", "stateslug", "total_hotels", "cities")}, "featured": [h["id"] for h in hub["featured_hotels"]]}


def test_hotel_state_list_same_as_the_old_query():
    old = rows("""SELECT stateslug, state, COUNT(*) AS hotel_count, COUNT(DISTINCT cityslug) AS city_count FROM hotels
                  WHERE is_active = 1 AND stateslug IS NOT NULL AND stateslug != '' GROUP BY stateslug, state ORDER BY state""")
    new = hotels._query_hotel_states_sync()
    assert new["states"] == old and new["total_states"] == len(old) > 10
    assert all(type(s["hotel_count"]) is int and type(s["city_count"]) is int for s in new["states"])


def test_hotel_state_pages_same_as_the_old_queries():
    states = [r["s"] for r in rows("SELECT DISTINCT stateslug AS s FROM hotels")]
    for slug in states + [s.replace("-", "") for s in states if "-" in s]:
        assert _new_hub(slug) == _old_hub(slug) is not None, slug


def test_hotel_city_name_in_the_state_address_same_as_before():
    cities = [r["c"] for r in rows("SELECT DISTINCT cityslug AS c FROM hotels WHERE cityslug <> '' ORDER BY c")]
    chosen = random.Random(1).sample(cities, 25) + ["jaipur", "munnar"] + [c.replace("-", "") for c in cities if "-" in c][:5]
    for slug in chosen:
        assert _new_hub(slug) == _old_hub(slug), slug


@pytest.mark.parametrize("text", SPECIAL[1:])
def test_hotel_special_and_unknown_state(text):
    assert _new_hub(text) == _old_hub(text)


def test_hotel_spellings_that_differ_only_by_hyphen_are_combined(monkeypatch):
    """Not in today's data, but the old query allowed it: 'west-bengal' and 'westbengal' are one state."""
    with get_db_connection() as conn:
        hotel_id = conn.execute("SELECT id FROM hotels WHERE stateslug = 'west-bengal' AND is_active = 1 ORDER BY id DESC LIMIT 1").fetchone()[0]
        conn.execute("UPDATE hotels SET stateslug = 'westbengal' WHERE id = ?", (hotel_id,))
    try:
        new = _new_hub("west-bengal")
        assert new["total_hotels"] == _old_hub("west-bengal")["total_hotels"]
        assert new == _old_hub("west-bengal")
    finally:
        with get_db_connection() as conn:
            conn.execute("UPDATE hotels SET stateslug = 'west-bengal' WHERE id = ?", (hotel_id,))


def test_hotel_state_page_uses_the_state_index(queries):
    hotels._query_state_hotels_hub_sync("kerala", "kerala")
    for sql, params in list(queries):
        if "FROM hotels WHERE stateslug IN" in sql and "ORDER BY id" not in sql:
            plan = rows("EXPLAIN " + sql, params)
            assert plan[0]["key"] == "idx_state_city", (sql, plan)


# --------------------------------------------------------------------------- #
# Airports
# --------------------------------------------------------------------------- #
from flight_aggregator.services.flight_schedule_service import FlightScheduleService  # noqa: E402


def _old_airport(text):
    if not text:
        return None
    cleaned = text.strip().replace("-", " ")
    code = FlightScheduleService.CITY_ALIASES.get("".join(ch for ch in cleaned if ch.isascii() and ch.isalnum()).lower())
    like = f"%{cleaned.lower()}%"
    for sql, value in (
        *([("SELECT * FROM airports WHERE upper(iata_code) = ?", code)] if code else []),
        ("SELECT * FROM airports WHERE upper(iata_code) = ?", text.strip().upper()),
        ("SELECT * FROM airports WHERE lower(city) = lower(?)", cleaned),
        ("SELECT * FROM airports WHERE lower(city) LIKE ? ORDER BY length(city) ASC LIMIT 1", like),
        ("SELECT * FROM airports WHERE lower(name) LIKE ? LIMIT 1", like),
    ):
        found = rows(sql, (value,))
        if found:
            return found[0]
    return None


def test_airport_lookup_same_as_the_old_queries():
    airports = rows("SELECT iata_code, city, name FROM airports")
    inputs = {v for a in airports for v in a.values() if v} | set(FlightScheduleService.CITY_ALIASES)
    inputs |= {f(v) for v in set(inputs) for f in (str.lower, str.upper)}
    inputs |= {v.replace(" ", "-") for v in set(inputs)} | {"del", "new", "goa", "port blair", "inter"} | set(SPECIAL)
    assert len(inputs) > 300
    for text in inputs:
        assert FlightScheduleService.find_airport(text) == _old_airport(text), text


def test_airport_exact_lookups_use_indexes():
    for column, key, value in (("iata_code", "ix_airports_iata_code", "DEL"), ("city", "ix_airports_city", "Mumbai")):
        plan = rows(f"EXPLAIN SELECT * FROM airports WHERE {column} = ?", (value,))
        assert plan[0]["key"] == key, plan
