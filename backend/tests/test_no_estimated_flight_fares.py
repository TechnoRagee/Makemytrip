"""
Flights without a row in flight_fares have no fare: the API must not work one out (it used to return a
price from the distance, always with 9 seats), and the pages must say "Fare unavailable" and offer
nothing to confirm. Uses the mirrored real flights; fares inserted here are removed again.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_phase4_fixes import FS_PRE, SEARCH_PRE, _node, _read, _with  # noqa: E402

import flight_aggregator.cache as cache_mod  # noqa: E402
from flight_aggregator.cache.memory_cache import MemoryCache  # noqa: E402
from flight_aggregator.core.config import settings  # noqa: E402
from flight_aggregator.core.db_helper import get_db_connection  # noqa: E402

FS, APP = "frontend/js/flight_search.js", "frontend/js/app.js"


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(cache_mod, "_cache_instance", MemoryCache())
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(settings, "MOCK_DATA_ENABLED", False)


@pytest.fixture(scope="module")
def route_day():
    """A real route and day on which several flights exist and none has a fare."""
    with get_db_connection() as conn:
        row = conn.execute("""
            SELECT o.iata_code AS o, d.iata_code AS d, DATE(f.departure_time) AS day, COUNT(*) AS n
            FROM flights f JOIN routes r ON r.id = f.route_id
            JOIN airports o ON o.id = r.origin_airport_id JOIN airports d ON d.id = r.destination_airport_id
            LEFT JOIN flight_fares ff ON ff.flight_id = f.id
            GROUP BY o.iata_code, d.iata_code, DATE(f.departure_time)
            HAVING COUNT(ff.id) = 0 AND COUNT(*) BETWEEN 5 AND 20 ORDER BY day DESC, n DESC LIMIT 1
        """).fetchone()
    assert row
    return row


@pytest.fixture
def search(client, auth_headers, route_day):
    async def _search(**params):
        query = {"origin": route_day["o"], "destination": route_day["d"], "departure_date": str(route_day["day"]), "page_size": 100, **params}
        res = await client.get("/flights/search", params=query, headers=auth_headers)
        assert res.status_code == 200, res.text
        return res.json()["flights"]

    return _search


@pytest.fixture
def published_fare():
    """Insert real fare rows for a flight; removed afterwards."""
    inserted = []

    def _add(flight_id, total, seats=None, cabin="ECONOMY"):
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("INSERT INTO fare_classes (code, cabin_class, name, baggage_cabin, baggage_checkin, is_refundable, uuid, created_at, updated_at) "
                        "VALUES ('PYT', ?, 'Pytest Fare', '8 kg', '20 kg', 1, UUID(), NOW(), NOW())", (cabin,))
            class_id = cur.lastrowid
            cur.execute("INSERT INTO flight_fares (flight_id, fare_class_id, base_fare, taxes, total_fare, currency, seats_available, is_current, recorded_at, uuid, created_at, updated_at) "
                        "VALUES (?, ?, ?, 0, ?, 'INR', ?, 1, NOW(), UUID(), NOW(), NOW())", (flight_id, class_id, total, total, seats))
            inserted.append((cur.lastrowid, class_id))

    yield _add
    with get_db_connection() as conn:
        for fare_id, class_id in inserted:
            conn.execute("DELETE FROM flight_fares WHERE id = ?", (fare_id,))
            conn.execute("DELETE FROM fare_classes WHERE id = ?", (class_id,))


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("params", [
    {}, {"cabin_class": "BUSINESS"}, {"cabin_class": "PREMIUM_ECONOMY"}, {"sort_by": "price_desc"}, {"sort_by": "departure_asc"}, {"max_price": 100},
])
async def test_flights_without_a_published_fare_are_listed_without_one(search, route_day, params):
    for _ in ("from MySQL", "from the cache"):
        flights = await search(**params)
        assert len(flights) == route_day["n"]
        assert all(f["fares"] == [] for f in flights)


async def test_published_fares_are_returned_unchanged(search, route_day, published_fare):
    ids = [f["id"] for f in await search()]
    published_fare(ids[0], 7100.5, seats=3)
    published_fare(ids[1], 4200, seats=None)
    cache_mod._cache_instance = MemoryCache()

    flights = await search(sort_by="price_asc")
    assert [f["id"] for f in flights[:2]] == [ids[1], ids[0]] and len(flights) == route_day["n"]
    assert [(f["total_fare"], f["seats_available"], f["baggage_checkin"]) for x in flights for f in x["fares"]] == [(4200.0, None, "20 kg"), (7100.5, 3, "20 kg")]
    assert [f["id"] for f in (await search(sort_by="price_desc"))[:2]] == [ids[0], ids[1]]

    # a price limit removes a fare above it, and keeps flights whose price is not known
    limited = {f["id"] for f in await search(max_price=5000)}
    assert limited == {f["id"] for f in flights} - {ids[0]}


async def test_estimated_fares_cached_by_the_old_version_are_not_served(search, client, auth_headers, route_day):
    flights = await search()
    cache = cache_mod._cache_instance
    old_style = [k.rsplit(":v2", 1)[0] for k in list(cache._store) if k.startswith("flight_search:")]
    assert old_style
    for key in old_style:
        await cache.set(key, {"poison": True}, ttl_seconds=60)
    assert await search() == flights


async def test_trip_comparison_has_no_zero_price_or_invented_seats(client, auth_headers, route_day, published_fare, search):
    from flight_aggregator.services import multimodal_service as mm

    async def compare(**kw):
        params = {"origin": route_day["o"], "destination": route_day["d"], "travel_date": str(route_day["day"]), **kw}
        res = await client.get("/trips/search", params=params, headers=auth_headers)
        assert res.status_code == 200, res.text
        return res.json()

    data = await compare()
    flights = [o for o in data["ranked_options"] if o["mode"] == "FLIGHT"]
    assert flights and all(o["starting_price"] is None and o["availability_summary"] == "Fare unavailable" for o in flights)
    assert data["summary"]["cheapest_price"] != 0
    if all(o["starting_price"] is None for o in data["ranked_options"]):
        assert data["summary"]["cheapest_mode"] is None and data["summary"]["cheapest_price"] is None

    ids = [f["id"] for f in await search(page_size=20)]
    published_fare(ids[-1], 10, seats=None)
    cache_mod._cache_instance = MemoryCache()
    data = await compare()
    first = data["ranked_options"][0]
    assert first["starting_price"] == 10 and first["availability_summary"] == "Availability not published"
    assert (data["summary"]["cheapest_mode"], data["summary"]["cheapest_price"]) == ("FLIGHT", 10)
    assert mm._unknown_availability([]) == "Fare unavailable"


def test_no_fare_formula_left():
    source = _read("backend/src/flight_aggregator/services/flight_service.py") + _read("backend/src/flight_aggregator/services/multimodal_service.py")
    for text in ("4.15", "0.12", "1850", "seats_available=9", "distance_km", "else 0.0", "else 10"):
        assert text not in source, text


# --------------------------------------------------------------------------- #
# Pages (the real scripts, run under node)
# --------------------------------------------------------------------------- #
INVENTED = ("₹", " kg", "seats left", "Guaranteed", "PNR", "BOARDING PASS", "LOWEST FARE", "Book Saver", "Flexi", "SUPER 6E", "confirmFlightTicket", "CONFIRM")


def _flight_page(fares):
    return _node(_with(FS, f"""
      for (const id of ['fs-cards-feed', 'fs-available-badge', 'fs-chips-container', 'booking-modal', 'book-modal-title', 'book-modal-content']) mk(id);
      globalThis.getMakeMyTripFlightUrl = () => 'https://www.makemytrip.com/flights/';
      const api = [{{ flight_number: '6E-1', airline: {{ name: 'IndiGo', iata_code: '6E' }}, departure_time: '2026-12-20T06:00:00',
                     arrival_time: '2026-12-20T08:10:00', duration_minutes: 130, stops: 1, fares: {json.dumps(fares)} }}];
      fsState.allFlights = transformApiFlights(api, {{ code: 'DEL', terminal: 'T3' }}, {{ code: 'BOM', terminal: 'T2' }});
      renderFlightCards();
      openFlightBookingModal('6E-1');
      console.log(JSON.stringify({{ card: _els['fs-cards-feed'].children.map(c => c.innerHTML).join(''),
        title: _els['book-modal-title'].textContent, dialog: _els['book-modal-content'].innerHTML }}));
    """, FS_PRE))


def test_flight_card_and_dialog_without_a_fare_promise_nothing():
    out = _flight_page([])
    assert "Fare unavailable" in out["card"] and "fares have not been published for this flight" in out["card"]
    assert "Fare unavailable" in out["dialog"] and out["title"].startswith("Flight Details")
    assert "Book on MakeMyTrip" in out["dialog"]  # the real booking site stays reachable
    for text in INVENTED:
        assert text not in out["card"] and text not in out["dialog"], text


def test_flight_card_and_dialog_with_a_published_fare_still_show_it():
    out = _flight_page([{"total_fare": 5285, "seats_available": 3, "baggage_cabin": "7 kg", "baggage_checkin": "20 kg"}])
    assert "₹5,285" in out["card"] and "3 seats left" in out["card"] and "7 kg Cabin + 20 kg Check-in" in out["card"]
    assert "Book Saver" in out["card"] and "₹5,285" in out["dialog"] and out["title"].startswith("Confirm Booking")


@pytest.mark.parametrize("price,confirm", [(None, False), (4500, True)])
def test_general_booking_dialog_confirms_only_published_fares(price, confirm):
    out = _node(_with(APP, f"""
      for (const id of ['booking-modal', 'book-modal-title', 'book-modal-content']) mk(id);
      globalThis.getTransitProviderLogo = () => 'x.svg'; globalThis.lockPageScroll = () => {{}};
      const item = {{ mode: 'FLIGHT', provider_name: 'IndiGo', service_identifier: '6E-1', origin_display: 'Delhi (DEL)',
        destination_display: 'Mumbai (BOM)', departure_time: '2026-12-20T06:00:00', arrival_time: '2026-12-20T08:10:00',
        duration_formatted: '2h 10m', availability_summary: 'Fare unavailable', starting_price: {json.dumps(price)} }};
      openBookingTicket(encodeURIComponent(JSON.stringify(item)));
      console.log(JSON.stringify({{ html: _els['book-modal-content'].innerHTML }}));
    """, SEARCH_PRE))["html"]
    assert ("CONFIRM" in out) is confirm and ("₹4,500" in out) is confirm
    assert ("Fare unavailable" in out) is True and "Book on MakeMyTrip" in out


def test_unknown_seat_count_is_not_shown_as_seats_left():
    payload = {"flights": [{"airline": {"name": "IndiGo"}, "flight_number": "6E-1", "origin": {"city": "Delhi", "iata_code": "DEL"},
               "destination": {"city": "Mumbai", "iata_code": "BOM"}, "departure_time": "2026-12-20T06:00:00", "arrival_time": "2026-12-20T08:10:00",
               "duration_minutes": 130, "fares": [{"total_fare": 5000, "seats_available": None}]}]}
    out = _node(_with(APP, f"""
      selectedMode = 'FLIGHT'; globalThis.getTransitProviderLogo = () => 'x.svg';
      globalThis.fetch = async () => ({{ ok: true, json: async () => ({json.dumps(payload)}) }});
      await triggerSearch();
      console.log(JSON.stringify({{ avail: searchResults[0].availability_summary }}));
    """, SEARCH_PRE))
    assert out["avail"] == "Published fare"  # was "null seats left"
