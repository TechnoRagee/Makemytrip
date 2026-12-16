"""
A city name covers all the city's stations; a station name or code means that station only.
"delhi" to "mumbai" used to find nothing, because it meant DELHI and MUMBAI CENTRAL stations only.
"""
import itertools
import re

import pytest

from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.services.city_stations import CITY_ALIASES, CITY_STATIONS, city_key
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService as R, slugify


def rows(sql, params=None):
    with get_db_connection() as conn:
        return conn.execute(sql, params).fetchall()


def _place(text):
    with get_db_connection() as conn:
        return R._find_place(conn, text)


def test_every_listed_station_exists_once():
    stored = {r["stationcode"]: r["stationname"] for r in rows("SELECT stationcode, stationname FROM rail_stations")}
    listed = [code for codes in CITY_STATIONS.values() for code in codes]
    assert len(listed) == len(set(listed)) and set(listed) <= set(stored)
    assert set(CITY_ALIASES.values()) <= set(CITY_STATIONS)
    for city, word in (("delhi", "DELHI"), ("mumbai", "MUMBAI"), ("bengaluru", "BENGALURU"), ("chennai", "CHENNAI"), ("lucknow", "LUCKNOW"), ("kanpur", "KANPUR")):
        named = {code for code, name in stored.items() if word in name.split()}
        assert named <= set(CITY_STATIONS[city]), city  # no station carrying the city's name is forgotten


@pytest.mark.parametrize("text,city,includes", [
    ("delhi", "DELHI", {"NDLS", "DLI", "NZM", "ANVT"}), ("Delhi", "DELHI", {"NDLS"}), ("bangalore", "BENGALURU", {"SBC", "YPR"}),
    ("Bengaluru", "BENGALURU", {"SBC", "BNC", "KJM"}), ("mumbai", "MUMBAI", {"CSMT", "MMCT", "LTT", "BDTS"}), ("bombay", "MUMBAI", {"CSMT"}),
    ("kolkata", "KOLKATA", {"HWH", "SDAH", "KOAA"}), ("chennai", "CHENNAI", {"MAS", "MS"}), ("hyderabad", "HYDERABAD", {"SC", "HYB"}),
    ("prayagraj", "ALLAHABAD", {"ALD"}), ("goa", "GOA", {"MAO", "VSG"}), ("patna", "PATNA", {"PNBE", "RJPB"}),
])
def test_city_names_cover_all_stations(text, city, includes):
    place = _place(text)
    assert place["name"] == f"{city} (ALL STATIONS)" and includes <= set(place["codes"]) and len(place["stations"]) > 1


@pytest.mark.parametrize("text,code", [
    ("New Delhi", "NDLS"), ("new-delhi", "NDLS"), ("NDLS", "NDLS"), ("Delhi Junction", "DLI"), ("delhi-jn", "DLI"), ("delhi-station", "DLI"),
    ("old delhi", "DLI"), ("DLI", "DLI"), ("delhi cantt", "DEC"), ("H Nizamuddin", "NZM"), ("KSR Bengaluru", "SBC"), ("SBC", "SBC"),
    ("bengaluru-cant", "BNC"), ("yesvantpur-jn", "YPR"), ("mumbai central", "MMCT"), ("chennai-egmore", "MS"), ("kolkata-station", "KOAA"),
    ("howrah", "HWH"), ("patna-jn", "PNBE"), ("pune-jn", "PUNE"), ("PUNE JN", "PUNE"), ("surat-station", "ST"), ("secunderabad", "SC"),
])
def test_station_names_and_codes_mean_one_station(text, code):
    place = _place(text)
    assert place["codes"][0] == code and place["stations"] == [] and "(ALL STATIONS)" not in place["name"]


def test_the_reported_case():
    data = R.get_trains_between_stations("delhi", "mumbai")
    assert data["train_count"] >= 20
    stations = {(t["from_station"], t["to_station"]) for t in data["trains"]}
    assert {a for a, _ in stations} >= {"NEW DELHI", "H NIZAMUDDIN"} and len({b for _, b in stations}) > 1
    exact = R.get_trains_between_stations("new-delhi", "mumbai-central")
    assert 0 < exact["train_count"] < data["train_count"]
    assert {(t["from_station"], t["to_station"]) for t in exact["trains"]} == {("NEW DELHI", "MUMBAI CENTRAL")}
    assert R.get_trains_between_stations("delhi-junction", "mumbai-central")["train_count"] == 0


@pytest.mark.parametrize("source,destination", [("delhi", "mumbai"), ("bengaluru", "chennai"), ("kolkata", "patna"), ("delhi", "howrah-jn"), ("surat", "ahmedabad"), ("goa", "mumbai")])
def test_city_search_is_the_sum_of_its_stations_with_each_train_once(source, destination):
    def slugs(text):
        place = _place(text)
        return [s for s in (f"{c}" for c in place["codes"])] if place["stations"] else [text]

    data = R.get_trains_between_stations(source, destination)
    expected = set()
    for a, b in itertools.product(slugs(source), slugs(destination)):
        expected |= {t["trainno"] for t in R.get_trains_between_stations(a, b)["trains"]}
    listed = [(t["trainno"], t["dept_time"], t["arrv_time"], tuple(t["days"].values())) for t in data["trains"]]
    assert {n for n, *_ in listed} == expected and expected
    assert len(listed) == len(set(listed))
    per_train = max(sum(n == m for m, *_ in listed) for n in expected)
    assert per_train <= 2  # only trains with two real timetables
    assert [t["dept_time"] for t in data["trains"]] == sorted(t["dept_time"] for t in data["trains"])


def test_each_listed_journey_is_real_and_starts_where_the_train_starts():
    data = R.get_trains_between_stations("delhi", "mumbai")
    for t in data["trains"]:
        halt = rows("""SELECT 1 FROM rail_route a JOIN rail_route b ON b.trainno = a.trainno AND b.train_type = a.train_type AND a.stationno < b.stationno
                       WHERE a.trainno = ? AND a.stationname = ? AND a.departuretime = ? AND b.stationname = ? AND b.arrivaltime = ?""",
                    (t["trainno"], t["from_station"], t["dept_time"], t["to_station"], t["arrv_time"]))
        assert halt, t["trainno"]
        ends = rows("SELECT origin_stationname AS o, origin_slug AS s, destination_stationname AS d, dest_slug AS e FROM rail_time WHERE trainno = ?", (t["trainno"],))[0]
        if ends["s"] in _place("delhi")["slugs"]:
            assert t["from_station"] == ends["o"]
        if ends["e"] in _place("mumbai")["slugs"]:
            assert t["to_station"] == ends["d"]
        assert t["from_station"] not in t["also_from"] and t["to_station"] not in t["also_to"]


def test_train_whose_stop_list_lacks_its_first_station_is_kept():
    assert rows("SELECT 1 FROM rail_time WHERE trainno = '54075' AND origin_slug = 'sitapur-city'")
    assert not rows("SELECT 1 FROM rail_route WHERE trainno = '54075' AND station_slug = 'sitapur-city'")
    found = [t for t in R.get_trains_between_stations("sitapur-city", "delhi")["trains"] if t["trainno"] == "54075"]
    assert [(t["from_station"], t["to_station"]) for t in found] == [("SITAPUR CITY", "DELHI")]


def test_trains_to_a_city_and_to_one_station():
    city, station = R.get_trains_to_destination("delhi"), R.get_trains_to_destination("new-delhi")
    assert {t["destination"] for t in city["trains"]} >= {"DELHI", "NEW DELHI", "H NIZAMUDDIN", "ANAND VIHAR TRM"}
    assert {t["destination"] for t in station["trains"]} == {"NEW DELHI"}
    assert {t["destination"] for t in R.get_trains_to_destination("delhi-station")["trains"]} == {"DELHI"}


def test_suggestions_offer_the_city_and_keep_the_station_apart():
    found = R.search_stations("delhi")
    assert found[0] == {"code": "CITY", "name": "DELHI", "display": "DELHI - all stations", "value": "Delhi"}
    assert R.search_stations("bangal")[0]["value"] == "Bengaluru"
    assert R.search_stations("NDLS")[0]["code"] == "NDLS" and R.search_stations("PUNE")[0]["code"] == "PUNE"
    assert len(R.search_stations("delhi", limit=3)) == 3
    # what the search form sends for each suggestion (text in brackets, spaces to hyphens) finds that place again
    for term in ("delhi", "kolkata", "surat", "jaipur", "nagpur"):
        for s in R.search_stations(term):
            inside = re.search(r"\((.*)\)", s["value"])
            place = _place(slugify(inside.group(1) if inside else s["value"]))
            assert place["stations"] if s["code"] == "CITY" else (s["code"] in place["codes"] and not place["stations"]), s


async def test_pages(client):
    page = (await client.get("/railway-timetable/trains-from-delhi-to-mumbai.html")).text
    assert "DELHI (ALL STATIONS)" in page and "DELHI includes: NEW DELHI" in page and "H NIZAMUDDIN" in page and "Also:" in page
    assert 'canonical" href="https://www.mapsofindia.com/railway-timetable/trains-from-delhi-to-mumbai.html"' in page
    assert 'encodeURIComponent("delhi")' in page  # the fare lookup asks for the same place
    old_name = (await client.get("/railway-timetable/trains-from-bangalore-to-chennai.html")).text
    assert 'canonical" href="https://www.mapsofindia.com/railway-timetable/trains-from-bengaluru-to-chennai.html"' in old_name
    exact = (await client.get("/railway-timetable/trains-from-new-delhi-to-howrah-jn.html")).text
    assert "(ALL STATIONS)" not in exact and "includes:" not in exact
    arrivals = (await client.get("/railway-timetable/trains-to-delhi.html")).text
    assert "Includes: NEW DELHI" in arrivals and "ANAND VIHAR TRM" in arrivals
    fares = (await client.get("/api/railway-timetable/live-fares?origin=delhi&destination=mumbai")).json()
    assert fares["total_trains"] >= 20


def test_ordinary_names_are_not_cities():
    assert [city_key(s) for s in ("new-delhi", "patna-jn", "howrah-jn", "", "delhi-junction", "xyz")] == [None] * 6
