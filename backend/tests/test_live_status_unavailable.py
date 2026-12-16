"""
No live tracking source is connected. The status API used to invent positions, speeds, gates and "on
time", and the pages made up their own when the API failed. Both may only show the stored timetable.
"""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_phase4_fixes import FS_PRE, _node, _read, _with  # noqa: E402

from flight_aggregator.core.config import settings  # noqa: E402
from flight_aggregator.core.db_helper import get_db_connection  # noqa: E402

APP, FS = "frontend/js/app.js", "frontend/js/flight_search.js"
PAGES = ["flights", "trains", "buses", "city-buses", "flight-search"]
INVENTED = re.compile(
    r"speed|km/h|altitude|\d+,000 ft|\bgate\b|platform \d|next (stop|halt)|current (station|location)|\bETA\b|occupancy|on.?time|on schedule|"
    r"airborne|en route|running|NavIC|ADS-B|RTIS|FASTag|telemetry|satellite", re.I)


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


def rows(sql, params=None):
    with get_db_connection() as conn:
        return conn.execute(sql, params).fetchall()


async def _status(client, headers, query, mode="auto"):
    res = await client.get("/transit-status", params={"query": query, "mode": mode}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("query", ["12951", "813", "6E-204", "NG-Del-Mum-04", "RAJDHANI", "xyz", "0", "%", "' OR 1=1 -- "])
@pytest.mark.parametrize("mode", ["auto", "flight", "train", "citybus", "intercity"])
async def test_status_is_always_unavailable_and_invents_nothing(client, auth_headers, query, mode):
    data = await _status(client, auth_headers, query, mode)
    assert (data["status"], data["live_available"], data["live"]) == ("UNAVAILABLE", False, None)
    assert "Live status is not available" in data["message"]
    assert not INVENTED.search(json.dumps({**data, "query": ""}))


async def test_known_services_show_their_stored_timetable(client, auth_headers):
    train = (await _status(client, auth_headers, "12951"))["scheduled"][0]
    stored = rows("SELECT * FROM rail_time WHERE trainno = '12951'")[0]
    assert (train["name"], train["departure"], train["arrival"]) == (stored["trainname"], stored["dept_time"][:5], stored["arrv_time"][:5])
    assert (train["origin"], train["destination"]) == (stored["origin_stationname"], stored["destination_stationname"])
    assert (await client.get(train["url"])).status_code == 200
    assert len((await _status(client, auth_headers, "22120"))["scheduled"]) == 2  # two real timetables

    flight = rows("SELECT flight_number, scheduled_departure FROM flight_schedules ORDER BY id LIMIT 1")[0]
    for text in (flight["flight_number"], flight["flight_number"].replace("-", "").lower()):
        found = (await _status(client, auth_headers, text))["scheduled"]
        assert found and all(f["number"] == flight["flight_number"] for f in found)
        assert str(flight["scheduled_departure"])[:5] in [f["departure"] for f in found]

    bus = (await _status(client, auth_headers, "813", "citybus"))["scheduled"][0]
    assert bus["number"] == "813" and (await client.get(bus["url"])).status_code == 200


async def test_unknown_service_is_not_given_another_ones_details(client, auth_headers):
    """Any train used to be New Delhi-Mumbai near Kota; any flight 6E-204 from Delhi."""
    for query, mode in (("99999", "train"), ("ZZ-9999", "flight"), ("no-such-route", "citybus"), ("NG-1", "intercity"), ("", "auto")):
        data = await _status(client, auth_headers, query, mode)
        assert data["scheduled"] == [] and "No timetable was found" in data["message"]


async def test_flight_status_endpoint(client, auth_headers):
    flight = rows("SELECT flight_number, DATE(MIN(departure_time)) AS day FROM flights GROUP BY flight_number ORDER BY COUNT(*) DESC LIMIT 1")[0]
    res = (await client.get("/flight-status", params={"flight_number": flight["flight_number"], "date": str(flight["day"])}, headers=auth_headers)).json()
    assert res["live_available"] is False and res["results"]
    for r in res["results"]:
        assert (r["status"], r["delay_minutes"], r["gate"]) == ("UNAVAILABLE", None, None)
        assert r["scheduled_departure"].startswith(str(flight["day"]))
    unknown = (await client.get("/flight-status", params={"flight_number": "ZZ-9999"}, headers=auth_headers)).json()
    assert unknown["results"] == []  # was DEL-BOM, gate 14, belt 04


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
def _lookup(fetch_js):
    return _node(_with(APP, f"""
      mk('radar-input', {{ value: '12951' }}); mk('radar-result');
      globalThis.getPublicClientHeaders = async () => ({{}});
      globalThis.fetch = {fetch_js};
      await trackTransit();
      console.log(JSON.stringify({{ html: _els['radar-result'].innerHTML }}));
    """))["html"]


@pytest.mark.parametrize("fetch_js", ["async () => { throw new Error('offline'); }", "async () => ({ ok: false, status: 500 })"])
def test_failed_lookup_shows_unavailable_not_a_simulation(fetch_js):
    page = _lookup(fetch_js)
    assert "Live status is not available" in page and not INVENTED.search(re.sub(r'style="[^"]*"', "", page))


def test_lookup_shows_timetable_and_escapes_it():
    payload = {"message": "Live status is not available. No live tracking source is connected for this service.", "scheduled": [
        {"number": "12951", "name": "<img src=x>", "origin": "MUMBAI CENTRAL", "destination": "NEW DELHI", "departure": "17:00", "arrival": "08:35",
         "days": "Mon,Tue", "url": "/railway-timetable/x-12951.html"}]}
    page = _lookup(f"async () => ({{ ok: true, json: async () => ({json.dumps(payload)}) }})")
    assert "Live status is not available" in page and "17:00" in page and "Mon, Tue" in page and 'href="/railway-timetable/x-12951.html"' in page
    assert "<img" not in page and not INVENTED.search(re.sub(r'style="[^"]*"', "", page))


LEAFLET = """
  const drawn = { markers: 0, lines: [], popups: [] };
  const layer = { addTo() { return this; }, bindPopup(t) { drawn.popups.push(t); return this; }, openPopup() {} };
  globalThis.L = { map: () => ({ fitBounds() {}, remove() {}, invalidateSize() {} }), tileLayer: () => layer, divIcon: o => o, latLngBounds: p => p,
    polyline: p => { drawn.lines.push(p); return layer; }, marker: () => { drawn.markers++; return layer; } };
  globalThis.lockPageScroll = () => {}; globalThis.getTransitProviderLogo = () => 'x.svg';
"""


@pytest.mark.parametrize("mode", ["TRAIN", "BUS", "FLIGHT"])
def test_route_map_has_no_vehicle(mode):
    out = _node(_with(APP, LEAFLET + f"""
      for (const id of ['transit-map-modal','transit-popup-osm-map','tmm-kicker','tmm-title','tmm-service','tmm-status','tmm-times','tmm-price']) mk(id);
      const item = {{ mode: '{mode}', provider_name: 'X', service_identifier: '1', origin_display: 'Delhi (DEL)', destination_display: 'Mumbai (BOM)',
        departure_time: '2026-12-20T06:00:00', arrival_time: '2026-12-20T08:00:00', starting_price: null }};
      openTransitMapModal(item);
      initTransitOsmMap(TRANSIT_STATION_COORDINATES['DEL'], TRANSIT_STATION_COORDINATES['BOM'], '{mode}', item);
      console.log(JSON.stringify({{ ...drawn, status: _els['tmm-status'].textContent, kicker: _els['tmm-kicker'].textContent }}));
    """))
    assert out["status"] == "Live status unavailable" and "LIVE" not in out["kicker"]
    assert out["markers"] == 2 and len(out["lines"]) == 1 and len(out["lines"][0]) == 2  # A, B and a straight line
    assert not INVENTED.search(" ".join(out["popups"]))


def test_flight_map_has_no_aircraft_and_unknown_airports_get_no_map():
    out = _node(_with(FS, LEAFLET + """
      for (const id of ['flight-map-modal','flight-map-modal-title','fs-popup-osm-map','fmm-flight-no','fmm-status','fmm-times','fmm-price']) mk(id);
      openFlightMapModal('6E-1', 'DEL', 'BOM', 'IndiGo', '06:00', '08:10', 'Fare unavailable');
      initPopupOsmMap('6E-1', 'IndiGo', AIRPORT_COORDINATES.DEL, AIRPORT_COORDINATES.BOM, '06:00', '08:10');
      const status = _els['fmm-status'].textContent, seen = JSON.parse(JSON.stringify(drawn));
      initPopupOsmMap('6E-2', 'IndiGo', getAirportCoords('QQQ', null), AIRPORT_COORDINATES.BOM, '06:00', '08:10');
      console.log(JSON.stringify({ ...seen, status, after: drawn.markers, none: _els['fs-popup-osm-map'].innerHTML }));
    """, FS_PRE))
    assert out["status"] == "Live status unavailable"
    assert out["markers"] == out["after"] == 2 and len(out["lines"]) == 1 and not INVENTED.search(" ".join(out["popups"]))
    assert "map is not available" in out["none"]


def test_no_simulators_or_live_claims_left():
    scripts = _read(APP) + _read(FS)
    for text in ("synthesizeClientTelemetry", "OSM_FLIGHT_ROUTES", "getRoutePoints", "AIRBORNE", "ON SCHEDULE", "NavIC", "ADS-B", "34,000", "Live GPS",
                 "progressRatio", "planeLat", "ON-TIME RELIABILITY", "Active Buses"):
        assert text not in scripts, text
    for page in PAGES:
        source = _read(f"frontend/{page}.html")
        for text in ("AIRBORNE", "ON TIME<", "Live GPS", "GPS Tracker", "Vehicle Live", "Aircraft Live", "telemetry.", "ADS-B", "Live PNR", "BERTH TELEMETRY", "ROUTE TRACKING"):
            assert text not in source, (page, text)
    service = _read("backend/src/flight_aggregator/services/metadata_service.py")
    assert "speed_kmh" not in service and "get_transit_status" not in service
