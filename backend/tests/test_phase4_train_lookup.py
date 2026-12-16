"""Looking up one train: uses the trainno index and finds what it found before."""

import pytest

from flight_aggregator.core.db_helper import MySQLCursorWrapper, get_db_connection
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService

schedule = RailwayTimetableService.get_train_schedule


def test_lookup_by_number_uses_the_index(monkeypatch):
    seen = []
    original = MySQLCursorWrapper.execute
    monkeypatch.setattr(MySQLCursorWrapper, "execute", lambda self, q, p=None: (seen.append((q, p)), original(self, q, p))[1])
    assert schedule(trainno="12951")["trainno"] == "12951"
    monkeypatch.undo()
    sql, params = next(s for s in seen if "FROM rail_time" in s[0])
    with get_db_connection() as conn:
        assert conn.execute("EXPLAIN " + sql, params).fetchone()["key"] == "idx_trainno"


def test_number_lookup_accepts_and_rejects_the_same_input_as_before():
    assert schedule(trainno="012951") == schedule(trainno="12951")
    for text in ("12951 ", " 12951", "12951a", "abc", "0", "", "%", "1' OR '1'='1"):
        assert schedule(trainno=text) is None, text


def test_train_listed_twice_shows_its_first_row():
    with get_db_connection() as conn:
        twice = conn.execute("SELECT trainno, MIN(id) AS first_id FROM rail_time GROUP BY trainno HAVING COUNT(*) > 1").fetchall()
        assert twice
        for t in twice:
            first = conn.execute("SELECT slug, trainname FROM rail_time WHERE id = ?", (t["first_id"],)).fetchone()
            found = schedule(trainno=t["trainno"])
            assert (found["slug"], found["trainname"]) == (first["slug"], first["trainname"])


@pytest.mark.parametrize("args", [{"slug": "zzz"}, {"slug": "zzz", "source": "a", "destination": "b"}, {}])
def test_unknown_train(args):
    assert schedule(**args) is None
