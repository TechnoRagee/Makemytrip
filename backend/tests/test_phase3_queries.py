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

OLD_RAIL_SQL = """
    SELECT a.trainno, t.slug, t.trainname, a.departuretime AS dept_time, b.arrivaltime AS arrv_time,
           (b.distance - a.distance) AS distance_km
    FROM rail_route a
    JOIN rail_route b ON a.trainno = b.trainno AND a.stationno < b.stationno
    JOIN rail_time t ON CAST(a.trainno AS SIGNED) = CAST(t.trainno AS SIGNED)
    WHERE (a.station_slug = ? OR a.stationcode = ? OR a.stationname = ?)
      AND (b.station_slug = ? OR b.stationcode = ? OR b.stationname = ?)
"""


def _old_station(text):
    clean = rail.resolve_station_alias(text)
    found = rows("""
        SELECT stationcode, stationname FROM rail_stations
        WHERE station_slug = ? OR stationcode = ? OR stationname LIKE ? OR stationcode = ? OR stationname LIKE ? LIMIT 1
    """, (rail.slugify(clean), text.upper(), f"%{text}%", clean.upper(), f"%{clean}%"))
    code, name = (found[0]["stationcode"], found[0]["stationname"]) if found else (clean.upper(), clean.upper())
    return rail.slugify(clean), code, name


def _key(t):
    return (t["dept_time"], str(t["trainno"]), t["slug"], t["trainname"], t["arrv_time"], t["distance_km"])


def _station_pairs():
    top = [r["station_slug"] for r in rows("SELECT station_slug FROM rail_stations ORDER BY train_count DESC, stationcode LIMIT 50")]
    rng = random.Random(3)
    return [tuple(rng.sample(top, 2)) for _ in range(40)]


def test_rail_same_trains_as_the_old_query():
    # two-code stations, codes, names, renamed stations, lower case, partial names
    pairs = _station_pairs() + [
        ("DR", "KYN"), ("DDR", "KYN"), ("dadar", "pune-jn"), ("DADAR", "PUNE JN"), ("sabarmati-jn", "surat"),
        ("NAGARI", "chennai-central"), ("raghunathpur", "patna-jn"), ("prayagraj", "new-delhi"), ("PRYJ", "NDLS"),
        ("ndls", "hwh"), ("new delhi", "howrah"), ("delhi", "mumbai"), ("new-delhi", "new-delhi"),
    ]
    found = 0
    for src, dst in pairs:
        old = rows(OLD_RAIL_SQL, (*_old_station(src), *_old_station(dst)))
        if not old:
            continue
        new = rail.RailwayTimetableService.get_trains_between_stations(src, dst)["trains"]
        assert sorted(map(_key, new)) == sorted(map(_key, old)), (src, dst)
        assert [t["dept_time"] for t in new] == sorted(t["dept_time"] for t in old)
        found += len(new)
    assert found > 200


@pytest.mark.parametrize("text", SPECIAL)
def test_rail_special_and_unknown_input(text):
    for src, dst in ((text, "new-delhi"), ("new-delhi", text)):
        data = rail.RailwayTimetableService.get_trains_between_stations(src, dst)
        old = rows(OLD_RAIL_SQL, (*_old_station(src), *_old_station(dst)))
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
