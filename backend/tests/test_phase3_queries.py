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
