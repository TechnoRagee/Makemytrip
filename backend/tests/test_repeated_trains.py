"""
Trains that were imported twice. Exact repeats are shown once, real second timetables are kept, and the
stops of two copies are never combined. Nothing in the tables is changed. Uses the mirrored real data.
"""
import re
from collections import Counter

import pytest

from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService as R

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def rows(sql, params=None):
    with get_db_connection() as conn:
        return conn.execute(sql, params).fetchall()


@pytest.fixture(scope="module")
def repeated():
    found = [r["trainno"] for r in rows("SELECT DISTINCT trainno FROM (SELECT trainno FROM rail_route GROUP BY trainno, stationno HAVING COUNT(*) > 1) t")]
    assert len(found) == 17
    return found


def _on_route(source, destination, number):
    return [(t["dept_time"][:5], t["arrv_time"][:5], "".join("Y" if t["days"][d] else "-" for d in DAYS))
            for t in R.get_trains_between_stations(source, destination)["trains"] if t["trainno"] == number]


def test_the_reported_case_is_listed_once():
    assert _on_route("ahmedabad-jn", "mumbai-central", "12932") == [("06:00", "13:00", "YYYYYY-")]  # was 8 times
    assert _on_route("jaipur", "kota-jn", "19808") == [("00:30", "05:20", "YYYYYYY")]  # was 4 times


def test_a_real_second_timetable_is_kept_with_its_own_days():
    assert _on_route("karmali", "c-shivaji-mah-t", "22120") == [("09:00", "19:45", "-Y-Y--Y"), ("14:30", "23:00", "-YY-YYY")]
    assert len(_on_route("saharsa-jn", "amritsar-jn", "12203")) == 2

    train = R.get_train_schedule("22120")
    assert (train["halts"][0]["dep"], train["halts_count"]) == ("09:00:00", 8)
    other, = train["other_timetables"]
    assert (other["halts"][0]["dep"], other["halts"][-1]["arr"], len(other["halts"]), other["days_text"]) == ("14:30:00", "23:00:00", 7, "Tue, Wed, Fri, Sat, Sun")


def test_different_routes_under_one_number_are_not_combined():
    """12583 has a New Delhi-Manduadih and a Lucknow-Anand Vihar stop list; 22918 is similar."""
    assert _on_route("new-delhi", "bareilly", "12583") == [] and _on_route("haridwar-jn", "sealdah", "22918") == []
    train = R.get_train_schedule("22918")
    assert (train["halts"][0]["name"], train["halts"][-1]["name"]) == ("HARIDWAR JN", "BANDRA TERMINUS")
    other, = train["other_timetables"]
    assert (other["halts"][0]["name"], other["halts"][-1]["name"], other["days_text"]) == ("JAMMU TAWI", "SEALDAH", "")


def test_every_stop_appears_once_in_a_timetable(repeated):
    for number in repeated:
        train = R.get_train_schedule(number)
        for halts in (train["halts"], *(o["halts"] for o in train["other_timetables"])):
            order = [h["stationno"] for h in halts]
            assert order == sorted(set(order)), number
            distances = [h["distance"] for h in halts]
            assert distances == sorted(distances), number
        assert train["halts_count"] == len(train["halts"])


def test_no_stored_timetable_is_lost(repeated):
    """Every distinct stop row of these trains is still shown somewhere on the train's page."""
    for number in repeated:
        train = R.get_train_schedule(number)
        shown = {(h["stationno"], h["code"], h["distance"]) for halts in (train["halts"], *(o["halts"] for o in train["other_timetables"])) for h in halts}
        stored = {(r["stationno"], r["stationcode"], r["distance"]) for r in rows("SELECT stationno, stationcode, distance FROM rail_route WHERE trainno = ?", (number,))}
        assert shown == stored, number


def test_listed_journeys_exist_in_one_stop_list(repeated):
    for number in repeated:
        ends = rows("SELECT DISTINCT origin_slug AS o, dest_slug AS d FROM rail_time WHERE trainno = ?", (number,))[0]
        listed = _on_route(ends["o"], ends["d"], number)
        assert listed and len(listed) == len(set(listed)), number
        for dep, arr, _ in listed:
            assert rows("""SELECT 1 FROM rail_route a JOIN rail_route b ON b.trainno = a.trainno AND b.train_type = a.train_type AND a.stationno < b.stationno
                           WHERE a.trainno = ? AND a.station_slug = ? AND b.station_slug = ? AND a.departuretime LIKE ? AND b.arrivaltime LIKE ?""",
                        (number, ends["o"], ends["d"], f"{dep}%", f"{arr}%")), (number, dep, arr)


def test_trains_imported_once_are_unchanged(repeated):
    sample = [r["trainno"] for r in rows("SELECT trainno FROM rail_time GROUP BY trainno ORDER BY trainno") if r["trainno"] not in repeated][::60]
    for number in sample:
        train = R.get_train_schedule(number)
        stored = rows("SELECT stationno, stationcode FROM rail_route WHERE trainno = ? ORDER BY stationno", (number,))
        assert [(h["stationno"], h["code"]) for h in train["halts"]] == [(s["stationno"], s["stationcode"]) for s in stored]
        assert train["other_timetables"] == []


def test_destination_list_and_autocomplete():
    to_mumbai = Counter(t["trainno"] for t in R.get_trains_to_destination("mumbai-central")["trains"])
    assert to_mumbai["12932"] == 1
    assert Counter(t["trainno"] for t in R.get_trains_to_destination("c-shivaji-mah-t")["trains"])["22120"] == 2
    for term in ("12932", "tejas", "garib", "129"):
        numbers = [t["trainno"] for t in R.search_trains(term)]
        assert numbers and len(numbers) == len(set(numbers)), term
    assert len(R.search_trains("129", limit=12)) == 12


async def test_pages_show_both_timetables_or_one(client):
    async def page(number):
        res = await client.get(f"/railway-timetable/{number}.html", follow_redirects=True)
        assert res.status_code == 200
        return res.text

    two = await page("22120")
    assert two.count("Another Timetable Recorded") == 1 and "Runs Tue, Wed, Fri, Sat, Sun" in two and "14:30:00" in two
    one = await page("22625")
    assert "Another Timetable Recorded" not in one and len(re.findall(r">Day \d</span>", one)) == 11
    assert "Running days not recorded" in await page("22918")


def test_nothing_is_written():
    import inspect

    source = inspect.getsource(R)
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|REPLACE INTO|ALTER)\b", source)
