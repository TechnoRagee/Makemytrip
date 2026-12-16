"""
Which station a typed name means: exact, then starts-with, then the busiest. The search used to take
the first station containing the text, so "patna" was BHAWANIPATNA and "delhi" ADRSH NGR DELHI.
"""
import pytest

from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService as R


def _find(text):
    with get_db_connection() as conn:
        station = R._find_station(conn, text)
        return station and station["stationcode"]


@pytest.fixture(scope="module")
def stations():
    with get_db_connection() as conn:
        return conn.execute("SELECT stationcode, stationname, station_slug, train_count FROM rail_stations").fetchall()


@pytest.mark.parametrize("text,code", [
    ("patna", "PNBE"), ("Patna", "PNBE"), ("delhi", "DLI"), ("new delhi", "NDLS"), ("new-delhi", "NDLS"),
    ("agra", "AGC"), ("chennai", "MAS"), ("kanpur", "CNB"), ("lucknow", "LKO"), ("varanasi", "BSB"),
    ("allahabad", "ALD"), ("salem", "SA"), ("raipur", "R"), ("surat", "ST"), ("puri", "PURI"), ("una", "UHL"),
    ("nagpur", "NGP"), ("jaipur", "JP"), ("mumbai", "MMCT"), ("trivandrum", "TVC"), ("mysuru", "MYS"),
    ("gaya", "GAYA"), ("ara", "ARA"), ("new del", "NDLS"),
])
def test_city_names(text, code):
    assert _find(text) == code


@pytest.mark.parametrize("text,code", [("NDLS", "NDLS"), ("ndls", "NDLS"), ("R", "R"), ("ST", "ST"), ("DR", "DR"), ("PRYJ", "ALD"), ("prayagraj", "ALD"), ("RKMP", "HBJ")])
def test_codes_and_renamed_stations(text, code):
    assert _find(text) == code


def test_every_station_is_found_by_its_own_name_slug_and_code(stations):
    names = {s["stationcode"]: s["stationname"] for s in stations}
    slugs = {s["station_slug"] for s in stations}
    for s in stations[::25]:
        for text in (s["stationname"], s["station_slug"]):
            assert names[_find(text)] == s["stationname"], text
        if s["stationcode"].lower() not in slugs:  # a name wins over another station's code
            assert _find(s["stationcode"]) == s["stationcode"]


def test_the_three_steps(stations):
    """The rule itself, checked for the first word of every station name."""
    for text in sorted({s["station_slug"].split("-")[0] for s in stations if len(s["station_slug"].split("-")[0]) > 3})[::25]:
        exact = [s for s in stations if text in (s["station_slug"], s["stationcode"].lower())]
        candidates = exact or [s for s in stations if s["station_slug"].startswith(text)]
        code = _find(text)
        found = next(s for s in stations if s["stationcode"] == code)
        if exact:
            assert found in exact
        else:
            assert found in candidates and found["train_count"] == max(s["train_count"] for s in candidates), text


@pytest.mark.parametrize("text", ["", " ", "%", "_", "%%", "!", "zzzz", "'", "\\", "' OR 1=1 -- ", "दिल्ली", "bangalore", "x" * 300])
def test_unknown_text_finds_no_station(text):
    assert _find(text) is None


async def test_patna_and_delhi_route_pages(client):
    data = R.get_trains_between_stations("patna", "new-delhi")
    assert data["source"] == "PATNA JN" and data["train_count"] >= 10
    assert data["trains"] == R.get_trains_between_stations("patna-jn", "new-delhi")["trains"]
    page = await client.get("/railway-timetable/trains-from-patna-to-new-delhi.html")
    assert page.status_code == 200 and "PATNA JN" in page.text and "BHAWANIPATNA" not in page.text
    assert R.get_trains_between_stations("delhi", "mumbai")["source"] == "DELHI"


def test_route_without_a_direct_train_does_not_show_other_stations_trains():
    """The fallback compared names with LIKE, so 'patna' also brought in BHAWANIPATNA's trains."""
    with get_db_connection() as conn:
        pairs = conn.execute("SELECT DISTINCT origin_slug, dest_slug FROM rail_time ORDER BY origin_slug, dest_slug").fetchall()
        for p in pairs[::40]:
            data = R.get_trains_between_stations(p["origin_slug"], p["dest_slug"])
            assert data["train_count"] > 0, p
            for t in data["trains"]:
                stops = {r["station_slug"] for r in conn.execute("SELECT station_slug FROM rail_route WHERE trainno = ?", (t["trainno"],)).fetchall()}
                ends = conn.execute("SELECT origin_slug, dest_slug FROM rail_time WHERE trainno = ?", (t["trainno"],)).fetchone()
                assert {p["origin_slug"], p["dest_slug"]} <= stops | set(ends.values()), (p, t["trainno"])
    assert R.get_trains_between_stations("bhawanipatna", "zzzz")["trains"] == []


@pytest.mark.parametrize("place,heading,unwanted", [
    ("puri", "PURI", "IGATPURI"), ("hapa", "HAPA", "VISAKHAPATNAM"), ("patna", "PATNA JN", "BHAWANIPATNA"), ("okha", "OKHA", "NOKHA"),
])
def test_trains_to_a_place_matches_whole_words(place, heading, unwanted):
    data = R.get_trains_to_destination(place)
    assert data["destination"] == heading  # "hapa" used to be headed CHAPARMUKH JN, "puri" DHARMAPURI
    numbers = [t["trainno"] for t in data["trains"]]
    assert numbers
    with get_db_connection() as conn:
        ends = conn.execute(f"SELECT DISTINCT destination_stationname AS n FROM rail_time WHERE trainno IN ({','.join('?' * len(numbers))})", numbers).fetchall()
    assert all(unwanted not in e["n"] and f" {data['destination']} " in f" {e['n']} " for e in ends)


def test_trains_to_delhi_still_covers_the_citys_stations():
    numbers = [t["trainno"] for t in R.get_trains_to_destination("delhi")["trains"]]
    with get_db_connection() as conn:
        ends = {r["n"] for r in conn.execute(f"SELECT DISTINCT destination_stationname AS n FROM rail_time WHERE trainno IN ({','.join('?' * len(numbers))})", numbers).fetchall()}
    assert {"DELHI", "NEW DELHI"} <= ends
