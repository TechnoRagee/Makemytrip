"""
"Fare unavailable" instead of fake data.

When the API returns no fare (or no flights), the UI must say so. It must never show a
default price (4500 / 950 / 540...), synthesised class fares, guessed Tatkal surcharges,
invented fare breakdowns, made-up fare tiers or a generated flight schedule.
The real frontend files are executed under node (see test_phase4_fixes.py for the harness).
"""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_phase4_fixes import FS_PRE, SEARCH_PRE, _node, _read, _with  # noqa: E402

APP = "frontend/js/app.js"
FS = "frontend/js/flight_search.js"


def _api_train(fares):
    return {"name": "Rajdhani Express", "train_number": "12951", "train_type": "RAJDHANI",
            "origin": {"city": "Mumbai", "station_code": "MMCT"}, "destination": {"city": "Delhi", "station_code": "NDLS"},
            "departure_time": "2026-12-20T17:00:00", "arrival_time": "2026-12-21T08:35:00", "duration_minutes": 935,
            "fares": fares}


# --------------------------------------------------------------------------- #
# app.js result lists
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("mode,payload", [
    ("FLIGHT", {"flights": [{"airline": {"name": "IndiGo"}, "flight_number": "6E-1", "origin": {"city": "Delhi", "iata_code": "DEL"},
                             "destination": {"city": "Mumbai", "iata_code": "BOM"}, "departure_time": "2026-12-20T06:00:00",
                             "arrival_time": "2026-12-20T08:10:00", "duration_minutes": 130, "fares": []}]}),
    ("TRAIN", {"trains": [_api_train([])]}),
    ("BUS", {"buses": [{"operator": {"name": "Zingbus"}, "service_number": "ZB-1", "origin_city": "Delhi", "destination_city": "Mumbai",
                        "departure_time": "2026-12-20T18:30:00", "arrival_time": "2026-12-21T08:30:00", "duration_minutes": 840,
                        "bus_type": "AC_SLEEPER", "fares": []}]}),
])
def test_results_without_fares_say_fare_unavailable(mode, payload):
    js = f"""
      selectedMode = {json.dumps(mode)};
      globalThis.getTransitProviderLogo = () => 'x.svg';
      globalThis.fetch = async () => ({{ ok: true, json: async () => ({json.dumps(payload)}) }});
      await triggerSearch();
      const feed = document.getElementById('results-feed-list');
      const cards = feed.children.map(c => c.innerHTML).join('\\n');
      console.log(JSON.stringify({{ price: searchResults[0].starting_price, avail: searchResults[0].availability_summary,
        cards, hl: document.getElementById('hl-cheapest-price').textContent }}));
    """
    out = _node(_with(APP, js, SEARCH_PRE))
    assert out["price"] is None
    assert "Fare unavailable" in out["cards"]
    assert out["hl"] == "Fare unavailable"
    for fake in ("₹4,500", "₹950", "₹540", "₹715", "₹0"):
        assert fake not in out["cards"], fake
    if mode == "TRAIN":
        assert out["avail"] == "Fare unavailable"  # no invented "AVAILABLE"


def test_unpriced_results_sort_last_and_cheapest_ignores_them():
    js = """
      selectedMode = 'BUS';
      mk('sort-dropdown', { value: 'price' });
      const bus = (n, fare) => ({ operator: { name: n }, service_number: n, origin_city: 'A', destination_city: 'B',
        departure_time: '2026-12-20T10:00:00', arrival_time: '2026-12-20T12:00:00', duration_minutes: 120, bus_type: 'AC_SLEEPER',
        fares: fare ? [{ total_fare: fare }] : [] });
      globalThis.fetch = async () => ({ ok: true, json: async () => ({ buses: [bus('NOFARE', null), bus('B1200', 1200), bus('B1000', 1000)] }) });
      await triggerSearch();
      console.log(JSON.stringify({ order: searchResults.map(r => r.service_identifier), hl: document.getElementById('hl-cheapest-price').textContent }));
    """
    out = _node(_with(APP, js, SEARCH_PRE))
    assert out["order"] == ["B1000", "B1200", "NOFARE"]  # the old default (₹950) sorted first
    assert out["hl"] == "₹1,000"


# --------------------------------------------------------------------------- #
# Train class fares: only what the API returned
# --------------------------------------------------------------------------- #
def _class_fares(train_item_js, quota="GN"):
    js = f"""
      selectedTrainQuota = {json.dumps(quota)};
      const item = {train_item_js};
      const fares = getTrainClassFares(item);
      console.log(JSON.stringify({{ fares: fares.map(f => [f.code, f.price, f.availStatus]), drawer: renderTrainFareDrawer(item, 'T1') }}));
    """
    return _node(_with(APP, js))


def test_train_without_class_fares_gets_no_synthesised_classes():
    out = _class_fares("{ provider_name: 'Vande Bharat Express', service_identifier: '22436', quota: 'GN', starting_price: null, fares: [] }")
    assert out["fares"] == []
    assert "Fare unavailable: class-wise fares have not been published" in out["drawer"]
    assert "₹" not in out["drawer"]


def test_train_class_fares_are_api_values_without_guessed_tatkal_surcharge():
    fares = [{"travel_class": "3A", "quota": "TATKAL", "total_fare": 2205, "base_fare": 2100, "taxes": 105, "availability_status": "AVAILABLE-42"},
             {"travel_class": "2A", "quota": "TATKAL", "total_fare": 3150, "base_fare": 3000, "taxes": 150, "availability_status": "WL-8"}]
    out = _class_fares(json.dumps({"provider_name": "Rajdhani Express", "service_identifier": "12951", "quota": "TATKAL", "fares": fares}), "TATKAL")
    # previously 3A became 2205 + 350 and the status was rewritten to "TATKAL AVAILABLE-42"
    assert out["fares"] == [["3A", 2205, "AVAILABLE-42"], ["2A", 3150, "WL-8"]]


def test_train_fare_for_other_quota_is_not_shown_as_this_quota():
    fares = [{"travel_class": "3A", "quota": "GENERAL", "total_fare": 1850, "availability_status": "AVAILABLE-42"}]
    out = _class_fares(json.dumps({"provider_name": "Rajdhani", "service_identifier": "12951", "quota": "TATKAL", "fares": fares}), "TATKAL")
    assert out["fares"] == [["3A", None, "Fare unavailable for TATKAL quota"]]
    assert "Fare unavailable" in out["drawer"] and "disabled" in out["drawer"]
    gn = _class_fares(json.dumps({"provider_name": "Rajdhani", "service_identifier": "12951", "quota": "GN", "fares": fares}), "GN")
    assert gn["fares"] == [["3A", 1850, "AVAILABLE-42"]]  # GENERAL == GN


def test_train_booking_breakdown_uses_api_base_and_taxes():
    fares = [{"travel_class": "3A", "quota": "GN", "total_fare": 1942.5, "base_fare": 1850, "taxes": 92.5, "availability_status": "AVAILABLE-42"}]
    js = f"""
      mk('booking-modal'); mk('book-modal-title'); mk('book-modal-content');
      globalThis.lockPageScroll = () => {{}};
      window.currentTrainItems = [{{ provider_name: 'Rajdhani Express', service_identifier: '12951', quota: 'GN',
        departure_time: '2026-12-20T17:00:00', arrival_time: '2026-12-21T08:35:00', fares: {json.dumps(fares)} }}];
      openTrainBookingModalWithClass(0, 'AC 3-Tier (3A)', 1942.5, 'AVAILABLE-42', 'GN');
      console.log(JSON.stringify({{ html: _els['book-modal-content'].innerHTML }}));
    """
    html = _node(_with(APP, js))["html"]
    assert "₹1,850" in html and "₹93" in html and "₹1,943" in html  # API base + taxes = total
    assert "Reservation &amp; Superfast Surcharge" not in html and "Reservation & Superfast Surcharge" not in html
    assert "GST (5% Rail AC/Catering)" not in html


def test_app_js_has_no_default_prices_left():
    src = _read(APP)
    for fake in (": 4500,", ": 950,", "715 : 540", "|| 950)", "basePrice", "tatkalSurcharge", "fmtAvail(",
                 "Synthesize realistic options", "TATKAL AVAILABLE 18", '"₹540"'):
        assert fake not in src, fake


# --------------------------------------------------------------------------- #
# flight_search.js
# --------------------------------------------------------------------------- #
def test_flight_cards_without_fare_show_unavailable_and_no_invented_tiers():
    js = """
      for (const id of ['fs-cards-feed', 'fs-available-badge', 'fs-chips-container']) mk(id);
      const api = [{ flight_number: '6E-1', airline: { name: 'IndiGo', iata_code: '6E' }, departure_time: '2026-12-20T06:00:00',
                     arrival_time: '2026-12-20T08:10:00', duration_minutes: null, stops: 1, fares: [] },
                   { flight_number: 'AI-2', airline: { name: 'Air India', iata_code: 'AI' }, departure_time: '2026-12-20T09:00:00',
                     arrival_time: '2026-12-20T11:10:00', duration_minutes: 130, stops: 0, fares: [{ total_fare: 5285.25 }] }];
      fsState.allFlights = transformApiFlights(api, { code: 'DEL', terminal: 'T3' }, { code: 'BOM', terminal: 'T2' });
      fsState.maxPrice = 1000; fsState.sortBy = 'cheapest';
      renderFlightCards();
      const html = _els['fs-cards-feed'].children.map(c => c.innerHTML).join('\\n');
      console.log(JSON.stringify({ flights: fsState.allFlights.map(f => [f.id, f.price, f.duration, f.routeLabel]), html }));
    """
    out = _node(_with(FS, js, FS_PRE))
    assert out["flights"] == [["6E-1", None, "—", "1 Stop"], ["AI-2", 5285, "2h 10m", "Non-stop"]]
    html = out["html"]
    assert "Fare unavailable" in html  # unpriced flight still listed (price filter ignores it)
    for fake in ("₹4,500", "₹6,035", "₹7,235", "+₹750", "+₹1,950", "via HYD", "2h 15m"):
        assert fake not in html, fake


def test_flight_search_has_no_generated_schedules_or_defaults_left():
    src = _read(FS)
    for fake in ("generateDynamicRouteFlights", "|| 4500", "|| 135", '"HYD"}', 'return "08:00"', "f.price + 750", "f.price + 1950"):
        assert fake not in src, fake


# --------------------------------------------------------------------------- #
# Railway route page (server-rendered)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_route_trains_unmatched_train_shows_fare_unavailable(client):
    r = await client.get("/railway-timetable/trains-from-new-delhi-to-mumbai-central.html")
    assert r.status_code == 200
    for fake in ("₹1,803", "₹3,525", "₹2,959", "₹4,445", "₹7,315", "₹485", "₹1,250", "₹1,780", "fallbackHtml"):
        assert fake not in r.text, fake
    script = re.search(r"(async function fetchLiveApiFares\(\) \{.*?\n  \})\n", r.text, re.S).group(1)
    esc = re.search(r"(function _escRailHtml\(val\) \{.*?\n    \})", r.text, re.S).group(1)
    from test_phase4_fixes import DOM_STUB
    js = DOM_STUB + esc + """
      const cell = mk('api-cell-12951');
      const row = new El(null); row.setAttribute('data-trainno', '12951'); row.setAttribute('data-type', 'rajdhani');
      _qsa['.api-fares-cell'] = [cell]; _qsa['.train-row'] = [row];
    """ + script + """
      (async () => {
        globalThis.fetch = async () => ({ ok: true, json: async () => ({ trains: {} }) });
        await fetchLiveApiFares();
        console.log(JSON.stringify({ html: cell.innerHTML }));
      })();
    """
    html = _node(js)["html"]
    assert "Fare unavailable" in html and "₹" not in html
