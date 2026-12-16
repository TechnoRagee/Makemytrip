"""
The facts in docs/conflicting-trains-12583-22918.md, and that the two routes stored under each number are
never combined. If a test fails because the records were corrected, update that document.
"""
import pytest

from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService as R

CASES = [  # number, its own list's type, the other list's type, the train the other list belongs to
    ("12583", "Double Decker Trains", "Sampark Kranti Trains", "12582"),
    ("22918", "Mail/Express/Superfast", "Humsafar Trains", "22318"),
]


def rows(sql, params):
    with get_db_connection() as conn:
        return conn.execute(sql, params).fetchall()


def _stops(number, train_type):
    return [tuple(r.values()) for r in rows(
        "SELECT stationno, stationcode, arrivaltime, departuretime, distance, day FROM rail_route WHERE trainno = ? AND train_type = ? ORDER BY stationno",
        (number, train_type))]


@pytest.mark.parametrize("number,own,other,owner", CASES)
def test_documented_evidence(number, own, other, owner):
    record, = rows("SELECT * FROM rail_time WHERE trainno = ?", (number,))
    mine, foreign = _stops(number, own), _stops(number, other)
    assert (mine[0][3], mine[-1][2]) == (record["dept_time"], record["arrv_time"])
    assert (foreign[0][3], foreign[-1][2]) != (record["dept_time"], record["arrv_time"])
    assert foreign == _stops(owner, other)  # every stop, time, distance and day


@pytest.mark.parametrize("number,own,other,owner", CASES)
def test_page_shows_the_trains_own_route_first_and_keeps_them_apart(number, own, other, owner):
    train = R.get_train_schedule(number)
    assert [h["code"] for h in train["halts"]] == [s[1] for s in _stops(number, own)]
    second, = train["other_timetables"]
    assert [h["code"] for h in second["halts"]] == [s[1] for s in _stops(number, other)] and second["days_text"] == ""
    mine, foreign = {h["station_slug"] for h in train["halts"]}, {h["station_slug"] for h in second["halts"]}
    for a in mine - foreign:
        for b in foreign - mine:
            for start, end in ((a, b), (b, a)):
                place = R.get_trains_between_stations(start, end)
                if not place["source_stations"] and not place["dest_stations"]:
                    assert number not in [t["trainno"] for t in place["trains"]], (start, end)
