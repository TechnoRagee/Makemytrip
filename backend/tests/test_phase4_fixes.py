"""
Phase 4 (frontend) regression tests: FE-01, FE-04, FE-05, FE-06.

The JavaScript is executed for real under node with a small fake DOM: the actual
frontend files (app.js, flight_search.js, hotels.js) and the actual rendered
templates are loaded, then their functions are called. Server-rendered pages are
fetched from the app running against the isolated test database.
"""
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
TEMPLATES = ROOT / "backend" / "src" / "flight_aggregator" / "templates"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# node harness: a minimal fake DOM that is enough for these scripts
# --------------------------------------------------------------------------- #
DOM_STUB = r"""
const _els = {}, _qsa = {}, _log = [];
class El {
  constructor(id, o = {}) {
    this.id = id; this.innerHTML = o.innerHTML || ""; this.textContent = o.textContent || "";
    this.value = o.value || ""; this.style = {}; this.dataset = o.dataset || {}; this.checked = o.checked !== undefined ? o.checked : true;
    this.disabled = false; this.children = []; this.parentNode = o.parent || null; this.attrs = {};
    this._classes = new Set(o.classes || []); this._qsa = o.qsa || {}; this._closest = o.closest || {};
    const self = this;
    this.classList = {
      add: (...c) => c.forEach(x => self._classes.add(x)),
      remove: (...c) => c.forEach(x => self._classes.delete(x)),
      toggle: (c, f) => { const on = f === undefined ? !self._classes.has(c) : !!f; on ? self._classes.add(c) : self._classes.delete(c); return on; },
      contains: c => self._classes.has(c),
    };
  }
  addEventListener() {} removeEventListener() {} focus() {} scrollIntoView() {} blur() {}
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  insertBefore(c) { this.children.push(c); c.parentNode = this; if (c.id) _els[c.id] = c; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k] ?? null; }
  querySelectorAll(s) { return this._qsa[s] || []; } querySelector(s) { return (this._qsa[s] || [])[0] || null; }
  closest(s) { return this._closest[s] || null; } contains() { return false; }
}
function mk(id, o) { const e = new El(id, o); if (id) _els[id] = e; return e; }
const document = {
  cookie: "", title: "",
  getElementById: id => _els[id] || null,
  querySelectorAll: s => _qsa[s] || [], querySelector: s => (_qsa[s] || [])[0] || null,
  addEventListener() {}, removeEventListener() {},
  createElement: () => new El(null), body: new El("body"), documentElement: new El("html"),
};
const window = { location: { pathname: "/", search: "", href: "", hostname: "localhost", origin: "http://localhost" },
                 addEventListener() {}, scrollTo() {}, history: { replaceState() {} } };
globalThis.document = document; globalThis.window = window;
globalThis.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
globalThis.sessionStorage = globalThis.localStorage;
globalThis.alert = m => _log.push(["alert", m]);
"""


def _node(js: str, tz: str = "Asia/Kolkata") -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    import os
    env = dict(os.environ, TZ=tz)
    # Scripts are fed on stdin: whole frontend files exceed the Windows command-line limit.
    proc = subprocess.run([node, "-"], input=js, capture_output=True, text=True, encoding="utf-8",
                          timeout=60, env=env)
    assert proc.returncode == 0, proc.stderr[-3000:]
    out = proc.stdout.strip().splitlines()
    return json.loads(out[-1])


def _with(script_rel: str, test_js: str, pre: str = "") -> str:
    """DOM stub + optional setup + the real script + an async test body that prints JSON."""
    return "\n".join([DOM_STUB, pre, _read(script_rel), "(async () => {", test_js, "})().catch(e => { console.error(e && e.stack || e); process.exit(3); });"])


# --------------------------------------------------------------------------- #
# FE-01 - dtc_bus/base.html hero search: complete form markup + null-safe autocomplete
# --------------------------------------------------------------------------- #
class _FormScan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.inputs_in_form, self.ids = [], {}, set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "form":
            self.stack.append(a.get("id"))
        if tag == "input" and a.get("id"):
            self.inputs_in_form[a["id"]] = self.stack[-1] if self.stack else None

    def handle_endtag(self, tag):
        if tag == "form" and self.stack:
            self.stack.pop()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/dtc-bus-route/", "/best-bus-route/"])
async def test_fe01_city_bus_hero_form_is_complete(client, path):
    r = await client.get(path)
    assert r.status_code == 200
    scan = _FormScan()
    scan.feed(r.text)
    assert {"dtcHeroSearch", "fromToForm", "originInput", "originMenu", "destinationInput", "destMenu",
            "busNoForm", "busNoInput", "busMenu"} <= scan.ids
    assert scan.inputs_in_form["originInput"] == "fromToForm"
    assert scan.inputs_in_form["destinationInput"] == "fromToForm"
    assert scan.inputs_in_form["busNoInput"] == "busNoForm"
    # the hero starts with its own <section>, not mid-form
    assert r.text.index('id="dtcHeroSearch"') < r.text.index('id="originInput"') < r.text.index('id="destinationInput"')


@pytest.mark.asyncio
async def test_fe01_autocomplete_setup_survives_missing_fields(client):
    r = await client.get("/dtc-bus-route/")
    script = re.search(r"<!-- Autocomplete and Form Redirection Script -->\s*<script>(.*?)</script>", r.text, re.S).group(1)
    # Only the bus-number field exists: the stop fields are missing on this simulated page.
    pre = """
      const wired = [];
      const busInput = mk('busNoInput'); busInput.addEventListener = (ev) => wired.push('busNoInput:' + ev);
      mk('busMenu');
    """
    out = _node(DOM_STUB + pre + script + "\nconsole.log(JSON.stringify({wired, city: currentCity, prefix: currentRoutePrefix}));")
    assert "busNoInput:input" in out["wired"]
    assert out["city"] == "Delhi" and out["prefix"] == "dtc-bus-route"


# --------------------------------------------------------------------------- #
# FE-04 - admin refresh feedback, resetMetroFilters, triggerSearch behaviour
# --------------------------------------------------------------------------- #
ADMIN_PRE = """
  mk('btn-admin-refresh'); mk('admin-status-alert');
  document.cookie = 'admin_csrf=tok123';
"""


@pytest.mark.parametrize("scenario,expect_ok,fragment", [
    ("ok", True, "started in background"),
    ("401", False, "not signed in as admin"),
    ("403", False, "not permitted"),
    ("500", False, "HTTP 500"),
    ("network", False, "could not reach the server"),
])
def test_fe04_admin_refresh_reports_real_outcome(scenario, expect_ok, fragment):
    js = f"""
      const sc = {json.dumps(scenario)};
      let sentHeaders = null;
      globalThis.fetch = async (url, opts) => {{
        sentHeaders = opts.headers;
        if (sc === 'network') throw new Error('Failed to fetch');
        const status = sc === 'ok' ? 200 : Number(sc);
        return {{ ok: status < 300, status, statusText: 'x',
                 json: async () => (status < 300 ? {{ status: 'triggered' }} : {{ detail: 'nope' }}) }};
      }};
      await triggerAdminRefresh();
      const a = document.getElementById('admin-status-alert');
      console.log(JSON.stringify({{ text: a.textContent, color: a.style.color, display: a.style.display,
                                    csrf: sentHeaders && sentHeaders['X-CSRF-Token'],
                                    btnDisabled: document.getElementById('btn-admin-refresh').disabled }}));
    """
    out = _node(_with("frontend/js/app.js", js, ADMIN_PRE))
    assert fragment in out["text"]
    assert out["display"] == "block" and out["btnDisabled"] is False
    assert out["color"] == ("#16a34a" if expect_ok else "#dc2626")
    assert out["text"].startswith("✓" if expect_ok else "✗")
    assert out["csrf"] == "tok123"


def test_fe04_flight_search_page_has_admin_status_alert():
    html = _read("frontend/flight-search.html")
    assert 'id="admin-status-alert"' in html and 'id="btn-admin-refresh"' in html


def test_fe04_reset_metro_filters_single_definition_clears_everything():
    src = _read("frontend/js/app.js")
    assert len(re.findall(r"function resetMetroFilters\s*\(", src)) == 1
    js = """
      for (const id of ['city-origin-input','city-dest-input','city-route-no-input','metro-route-search'])
        mk(id, { value: 'something' });
      mk('city-propulsion-display', { textContent: 'Electric AC' }); mk('city-propulsion-subtext', { textContent: 'Zero Emission' });
      mk('city-propulsion-dropdown');
      activeCityOrigin = 'x'; activeCityDest = 'y'; activeCityRouteNo = 'z'; activeSearchQuery = 'q'; activePropulsionFilter = 'ELECTRIC';
      resetMetroFilters();
      console.log(JSON.stringify({
        values: ['city-origin-input','city-dest-input','city-route-no-input','metro-route-search'].map(i => document.getElementById(i).value),
        state: [activeCityOrigin, activeCityDest, activeCityRouteNo, activeSearchQuery, activePropulsionFilter],
        label: document.getElementById('city-propulsion-display').textContent,
      }));
    """
    out = _node(_with("frontend/js/app.js", js))
    assert out["values"] == ["", "", "", ""]
    assert out["state"] == ["", "", "", "", "ALL"]
    assert out["label"] == "All Fleet"


SEARCH_PRE = """
  mk('origin-input', { value: 'Delhi' }); mk('dest-input', { value: 'Mumbai' });
  mk('dep-date-input', { value: '2026-12-20' }); mk('ret-date-input', { value: '' });
  mk('live-results-panel'); mk('results-feed-list');
  for (const id of ['hl-cheapest-price','hl-cheapest-desc','hl-fastest-time','hl-fastest-desc','hl-total-count','hl-total-breakdown']) mk(id);
  globalThis.getPublicClientHeaders = async () => ({});
"""


def test_fe04_failed_search_shows_error_not_simulated_results():
    js = """
      selectedMode = 'BUS';
      globalThis.fetch = async () => ({ ok: false, status: 503, json: async () => ({}) });
      await triggerSearch();
      const feed = document.getElementById('results-feed-list').innerHTML;
      console.log(JSON.stringify({ feed, n: searchResults.length, mockFn: typeof generateMockTransitOptions }));
    """
    out = _node(_with("frontend/js/app.js", js, SEARCH_PRE))
    assert out["n"] == 0
    assert "could not be loaded" in out["feed"] and "HTTP 503" in out["feed"]
    assert "Garib Rath" not in out["feed"] and "Zingbus" not in out["feed"]
    assert out["mockFn"] == "undefined"


def test_fe04_city_bus_mode_runs_city_search_without_fetch():
    js = """
      selectedMode = 'CITY_BUS';
      let fetched = 0, citySearch = 0;
      globalThis.fetch = async () => { fetched++; return { ok: true, json: async () => ({}) }; };
      triggerCitySearch = () => { citySearch++; };
      await triggerSearch();
      console.log(JSON.stringify({ fetched, citySearch }));
    """
    out = _node(_with("frontend/js/app.js", js, SEARCH_PRE))
    assert out == {"fetched": 0, "citySearch": 1}


@pytest.mark.parametrize("sort,expected", [("price", "price_asc"), ("duration", "duration_asc"), ("departure", "departure_asc")])
def test_fe04_flight_search_uses_chosen_sort(sort, expected):
    js = f"""
      selectedMode = 'FLIGHT';
      mk('sort-dropdown', {{ value: {json.dumps(sort)} }});
      let url = '';
      globalThis.fetch = async (u) => {{ url = u; return {{ ok: true, json: async () => ({{ flights: [] }}) }}; }};
      await triggerSearch();
      console.log(JSON.stringify({{ url }}));
    """
    out = _node(_with("frontend/js/app.js", js, SEARCH_PRE))
    assert f"sort_by={expected}" in out["url"]


def test_fe04_bus_results_sorted_by_chosen_order():
    js = """
      selectedMode = 'BUS';
      mk('sort-dropdown', { value: 'duration' });
      const bus = (n, dur, fare, dep) => ({ operator: { name: n }, service_number: n, origin_city: 'Delhi', destination_city: 'Mumbai',
        departure_time: dep, arrival_time: dep, duration_minutes: dur, bus_type: 'AC_SLEEPER', fares: [{ total_fare: fare }] });
      globalThis.fetch = async () => ({ ok: true, json: async () => ({ buses: [bus('A', 900, 500, '2026-12-20T16:00:00'), bus('B', 420, 900, '2026-12-20T07:30:00'), bus('C', 780, 700, '2026-12-20T20:15:00')] }) });
      await triggerSearch();
      console.log(JSON.stringify({ order: searchResults.map(r => r.service_identifier) }));
    """
    assert _node(_with("frontend/js/app.js", js, SEARCH_PRE))["order"] == ["B", "C", "A"]


@pytest.mark.parametrize("tz", ["Asia/Kolkata", "America/New_York", "UTC"])
def test_fe04_times_shown_as_ist_wall_clock_in_any_browser_timezone(tz):
    js = """
      console.log(JSON.stringify([
        _istHHMM('2026-12-20T18:30:00'), _istHHMM('2026-12-20T02:15:00'), _istHHMM('2026-12-20 23:50:00'),
        _istHHMM('2026-12-20T13:00:00Z'), _istHHMM('2026-12-20T18:30:00+05:30'), _istHHMM(null), _istHHMM('garbage'),
      ]));
    """
    out = _node(_with("frontend/js/app.js", js), tz=tz)
    assert out == ["18:30", "02:15", "23:50", "18:30", "18:30", "--:--", "--:--"]


def test_fe04_result_cards_use_ist_helper_and_no_invented_times():
    src = _read("frontend/js/app.js")
    assert "getUTCHours()).padStart(2, '0')}:${String(dep" not in src
    assert ': "06:00";' not in src and ': "14:30";' not in src


# --------------------------------------------------------------------------- #
# FE-05 - flight_search.js display bugs
# --------------------------------------------------------------------------- #
FS_PRE = """
  globalThis._fsGetAuthHeaders = async () => ({});
"""


def test_fe05_aircraft_object_rendered_as_text():
    js = """
      const api = [{ flight_number: '6E-1', airline: { name: 'IndiGo', iata_code: '6E' }, departure_time: '2026-12-20T06:00:00',
        arrival_time: '2026-12-20T08:15:00', duration_minutes: 135, stops: 0, fares: [{ total_fare: 5000 }],
        aircraft: { manufacturer: 'Airbus', model: 'A320neo', code: '32N' } },
        { flight_number: 'AI-2', airline: { name: 'Air India', iata_code: 'AI' }, departure_time: '2026-12-20T09:00:00',
        arrival_time: '2026-12-20T11:15:00', duration_minutes: 135, stops: 0, fares: [{ total_fare: 6000 }],
        aircraft: { manufacturer: 'Boeing', model: 'Boeing 787-8' } },
        { flight_number: 'QP-3', airline: { name: 'Akasa Air', iata_code: 'QP' }, departure_time: '2026-12-20T10:00:00',
        arrival_time: '2026-12-20T12:15:00', duration_minutes: 135, stops: 0, fares: [{ total_fare: 4000 }], aircraft: null }];
      const cards = transformApiFlights(api, { code: 'DEL', terminal: 'T3' }, { code: 'BOM', terminal: 'T2' });
      console.log(JSON.stringify(cards.map(c => [c.aircraft, c.depTime])));
    """
    out = _node(_with("frontend/js/flight_search.js", js, FS_PRE))
    assert out == [["Airbus A320neo", "06:00"], ["Boeing 787-8", "09:00"], ["Boeing 737 MAX", "10:00"]]
    assert all("[object Object]" not in a for a, _ in out)


@pytest.mark.parametrize("route", ["?origin=Mumbai&dest=Goa&date=2026-12-20", "?origin=Delhi&dest=Goa&date=2026-12-20"])
def test_fe05_route_without_flights_shows_empty_state_not_generated_schedule(route):
    # The BOM->GOI "unreachable branch" lived in generateDynamicRouteFlights, which invented
    # schedules for routes with no data. It is gone: an empty result now shows "No Flights Found".
    js = f"""
      window.location.search = {json.dumps(route)};
      for (const id of ['fs-cards-feed','fs-loading-view','fs-empty-view','fs-error-view']) mk(id);
      globalThis.fetch = async () => ({{ ok: true, json: async () => ({{ flights: [] }}) }});
      await initFlightSearchPage();
      console.log(JSON.stringify({{ view: fsState.activeView, n: fsState.allFlights.length,
        empty: _els['fs-empty-view'].style.display, gen: typeof generateDynamicRouteFlights }}));
    """
    out = _node(_with("frontend/js/flight_search.js", js, FS_PRE))
    assert out == {"view": "empty", "n": 0, "empty": "block", "gen": "undefined"}


def test_fe05_page_init_fills_summary_bar_and_hubs():
    js = """
      window.location.search = '?origin=Mumbai&dest=Goa&date=2026-12-20';
      for (const id of ['fs-bar-origin','fs-bar-dest','fs-bar-date','fs-results-title','fs-cards-feed','fs-loading-view','fs-empty-view','fs-error-view']) mk(id);
      globalThis.fetch = async () => ({ ok: true, json: async () => ({ flights: [] }) });
      await initFlightSearchPage();
      console.log(JSON.stringify({ o: _els['fs-bar-origin'].textContent, d: _els['fs-bar-dest'].textContent, date: _els['fs-bar-date'].textContent,
        hubs: [fsState.originHub && fsState.originHub.code, fsState.toHub && fsState.toHub.code], view: fsState.activeView }));
    """
    out = _node(_with("frontend/js/flight_search.js", js, FS_PRE))
    assert out["o"] == "Mumbai (BOM)" and out["d"] == "Goa (GOI)"
    assert "20" in out["date"] and "Dec" in out["date"]
    assert out["hubs"] == ["BOM", "GOI"] and out["view"] == "empty"  # API returned no flights


def test_fe05_api_failure_shows_error_state_not_generated_flights():
    js = """
      window.location.search = '?origin=Delhi&dest=Goa&date=2026-12-20';
      for (const id of ['fs-cards-feed','fs-loading-view','fs-empty-view','fs-error-view']) mk(id);
      globalThis.fetch = async () => ({ ok: false, status: 502, json: async () => ({}) });
      await initFlightSearchPage();
      console.log(JSON.stringify({ view: fsState.activeView, n: fsState.allFlights.length, err: _els['fs-error-view'].style.display }));
    """
    assert _node(_with("frontend/js/flight_search.js", js, FS_PRE)) == {"view": "error", "n": 0, "err": "block"}
    assert 'onclick="initFlightSearchPage()">Retry Connection' in _read("frontend/flight-search.html")


def test_fe05_fare_options_toggle_finds_card_by_rendered_class():
    js = """
      const drawer = mk('fare-drawer-6E-1', { classes: ['fs-fare-drawer'] }); drawer.style.display = 'none';
      const card = new El(null, { classes: ['fs-card'], qsa: { '.fs-fare-drawer': [drawer] } });
      const btn = new El(null, { closest: { '.fs-card': card } });
      _qsa['.fs-fare-drawer'] = [drawer]; _qsa['.fs-footer-right-link'] = [btn];
      toggleFareOptions(btn);
      console.log(JSON.stringify({ shown: drawer.style.display }));
    """
    assert _node(_with("frontend/js/flight_search.js", js, FS_PRE)) == {"shown": "block"}
    src = _read("frontend/js/flight_search.js")
    assert 'closest(".fs-flight-card")' not in src and 'card.className = "fs-card"' in src


def test_fe05_summary_bar_ids_exist_in_page():
    html = _read("frontend/flight-search.html")
    src = _read("frontend/js/flight_search.js")
    for el_id in set(re.findall(r'getElementById\("([^"]+)"\)', src)):
        if el_id.startswith(("fs-summary", "fs-bar")):
            assert f'id="{el_id}"' in html, el_id


# --------------------------------------------------------------------------- #
# FE-06 - hotels, pills, multi-city, railway loading states
# --------------------------------------------------------------------------- #
def _hotel_city_fn() -> str:
    html = _read("frontend/hotel-city.html")
    return re.search(r"(function parseCoordPair\(latRaw, lngRaw\) \{.*?\n    \})", html, re.S).group(1)


def test_fe06_hotel_city_coordinates_are_strict():
    js = _hotel_city_fn() + """
      console.log(JSON.stringify([
        parseCoordPair('15.49', '73.82'), parseCoordPair(15.49, 73.82), parseCoordPair('', ''), parseCoordPair('nan', 'nan'),
        parseCoordPair(null, 73.8), parseCoordPair('0', '0'), parseCoordPair(0, 0), parseCoordPair('91', '10'),
        parseCoordPair('10', '181'), parseCoordPair('12abc', '77'), parseCoordPair(' -33.9 ', '151.2'), parseCoordPair(undefined, undefined),
      ]));
    """
    out = _node(js)
    assert out == [[15.49, 73.82], [15.49, 73.82], None, None, None, None, None, None, None, None, [-33.9, 151.2], None]
    html = _read("frontend/hotel-city.html")
    # every coordinate decision goes through the strict parser
    assert "markerCoords(m) !== null" in html and "const hasCoords = coordPair !== null;" in html
    assert "const pair = parseCoordPair(lat, lng);" in html


def test_fe06_hotel_detail_title_is_null_safe():
    html = _read("frontend/hotel-detail.html")
    block = re.search(r"(// 1\. Page Title & Breadcrumbs.*?if \(pageTitleEl\) pageTitleEl\.textContent = titleText;)", html, re.S).group(1)
    js = DOM_STUB + "mk('pageTitle');\nconst results = [];\n" + "\n".join(
        f"{{ const h = {json.dumps(h)};\n{block}\nresults.push([document.title, _els['pageTitle'].textContent, hotelName]); }}"
        for h in ({"name": None, "city": None, "state": None}, {"name": "nan", "city": "Panaji", "state": "Goa"},
                  {"name": "Taj", "city": "Mumbai", "state": "Maharashtra"})
    ) + "\nconsole.log(JSON.stringify(results));"
    out = _node(js)
    assert out[0] == ["Hotel - Hotels, India | Maps of India"] * 2 + ["Hotel"]
    assert out[1][0] == "Hotel - Panaji, Goa | Maps of India"
    assert out[2][0] == "Taj - Mumbai, Maharashtra | Maps of India"
    assert not any("null" in t or "undefined" in t for row in out for t in row)
    assert "textContent = h.name" not in html


HOTELS_PRE = """
  const sub = mk('hotelLocationSubtext');
  const loc = mk('hotelLocationInput', { value: '' });
"""


@pytest.mark.parametrize("typed,api,expect_href,expect_msg", [
    ("Atlantis Nowhere", {"cities": [], "hotels": []}, "", "No destinations found"),
    ("Shimla", {"cities": [{"city": "Shimla", "state": "HP", "cityslug": "shimla", "stateslug": "himachal-pradesh"}], "hotels": []},
     "/hotels/himachal-pradesh/shimla", ""),
    ("Goa, India", None, "/hotels/goa/panaji", ""),
    ("Some Hotel", {"cities": [], "hotels": [{"name": "X", "cityslug": "ooty", "stateslug": "tamil-nadu"}]}, "/hotels/tamil-nadu/ooty", ""),
    ("Kochi", "http500", "", "unavailable"),
])
def test_fe06_hotel_search_no_silent_goa_redirect(typed, api, expect_href, expect_msg):
    js = f"""
      const api = {json.dumps(api)};
      document.getElementById('hotelLocationInput').value = {json.dumps(typed)};
      const HotelsApp = window.HotelsApp;
      HotelsApp.state.selectedStateSlug = null; HotelsApp.state.selectedCitySlug = null;
      globalThis.fetch = async () => (api === 'http500' ? {{ ok: false, status: 500, json: async () => ({{}}) }} : {{ ok: true, json: async () => api }});
      await HotelsApp.handleSearch();
      console.log(JSON.stringify({{ href: window.location.href, msg: _els['hotelLocationSubtext'].textContent }}));
    """
    out = _node(_with("frontend/js/hotels.js", js, HOTELS_PRE))
    assert out["href"] == expect_href
    assert expect_msg in out["msg"]
    assert "goa/panaji" not in out["href"] or typed.lower().startswith("goa")


def test_fe06_hotels_js_only_uses_elements_present_on_page():
    html = _read("frontend/hotels.html")
    src = _read("frontend/js/hotels.js")
    for el_id in set(re.findall(r"getElementById\('([^']+)'\)", src)):
        assert f'id="{el_id}"' in html, f"hotels.js looks up #{el_id} which hotels.html does not have"
    assert "/hotels/goa/panaji';\n    }," not in src.replace("\r\n", "\n")


def test_fe06_bus_type_pills_filter_results():
    html = _read("frontend/buses.html")
    for t in ("ALL", "AC_SLEEPER", "ELECTRIC"):
        assert f"setBusTypeFilter(this, '{t}')" in html
    js = """
      mk('results-feed-list');
      globalThis.getTransitProviderLogo = () => 'x.svg';
      const mkBus = (id, type) => ({ mode: 'BUS', provider_name: id, service_identifier: id, bus_type: type, starting_price: 500,
                                     duration_minutes: 600, departure_time: '2026-12-20T18:30:00', arrival_time: '2026-12-21T08:30:00' });
      searchResults = [mkBus('S1', 'AC_SLEEPER'), mkBus('E1', 'ELECTRIC_AC'), mkBus('N1', 'SEMI_SLEEPER'), mkBus('NS', 'NON_AC_SLEEPER')];
      const shown = {};
      for (const t of ['ALL', 'AC_SLEEPER', 'ELECTRIC']) {
        const pills = [new El(null), new El(null), new El(null)];
        const group = new El(null, { qsa: { '.type-pill': pills } });
        pills.forEach(p => p._closest = { '.trip-type-pillgroup': group });
        const btn = pills[['ALL', 'AC_SLEEPER', 'ELECTRIC'].indexOf(t)];
        setBusTypeFilter(btn, t);
        shown[t] = { n: searchResults.filter(o => _busTypeMatches(o.bus_type)).map(o => o.service_identifier),
                     active: pills.map(p => p.classList.contains('active')) };
      }
      console.log(JSON.stringify(shown));
    """
    out = _node(_with("frontend/js/app.js", js))
    assert out["ALL"]["n"] == ["S1", "E1", "N1", "NS"]
    assert out["AC_SLEEPER"]["n"] == ["S1"]
    assert out["ELECTRIC"]["n"] == ["E1"]
    assert out["ELECTRIC"]["active"] == [False, False, True]


def test_fe06_city_bus_pills_apply_fleet_filter():
    html = _read("frontend/city-buses.html")
    for pid, t in (("pill-all", "ALL"), ("pill-electric", "ELECTRIC"), ("pill-airport", "AIRPORT")):
        assert re.search(rf'id="{pid}" onclick="selectCityPropulsion\(\'{t}\'', html), pid
    js = """
      mk('pill-all'); mk('pill-electric'); mk('pill-airport'); mk('chip-electric');
      mk('city-propulsion-display'); mk('city-propulsion-subtext'); mk('city-propulsion-dropdown');
      applyMetroFiltersAndRender = () => {};
      selectCityPropulsion('ELECTRIC', 'Electric AC', 'Zero Emission', { stopPropagation() {} });
      console.log(JSON.stringify({ f: activePropulsionFilter, pill: _els['pill-electric'].classList.contains('active'),
                                   label: _els['city-propulsion-display'].textContent }));
    """
    assert _node(_with("frontend/js/app.js", js)) == {"f": "ELECTRIC", "pill": True, "label": "Electric AC"}


def test_fe06_multi_city_is_handled_explicitly():
    js = """
      const pills = ['Round Trip', 'One Way', 'Multi-City'].map(t => new El(null, { textContent: t }));
      const parent = new El(null);
      const group = new El(null, { qsa: { '.type-pill': pills }, parent });
      pills.forEach(p => p._closest = { '.trip-type-pillgroup': group });
      pills[1].classList.add('active');
      selectedTripType = 'oneway';
      setTripType(pills[2], 'multi');
      const note = document.getElementById('trip-type-notice');
      console.log(JSON.stringify({ type: selectedTripType, active: pills.map(p => p.classList.contains('active')),
                                   note: note && note.textContent, shown: note && note.style.display }));
    """
    out = _node(_with("frontend/js/app.js", js))
    assert out["type"] == "oneway"
    assert out["active"] == [False, True, False]
    assert "Multi-city search isn't available" in out["note"] and out["shown"] == "block"


def test_fe06_trip_type_sync_leaves_other_pill_groups_alone():
    src = _read("frontend/js/app.js")
    body = re.search(r"function setTripType\(btn, type\) \{(.*?)\n\}", src, re.S).group(1)
    assert 'document.querySelectorAll(".type-pill")' not in body


@pytest.mark.asyncio
async def test_fe06_train_schedule_live_fares_never_stay_loading(client):
    r = await client.get("/railway-timetable/12951.html", follow_redirects=True)
    assert r.status_code == 200
    script = re.search(r"<script>\s*(async function loadTrainFares\(\).*?)</script>", r.text, re.S).group(1)
    esc = re.search(r"(function _escRailHtml\(val\) \{.*?\n    \})", r.text, re.S).group(1)
    results = {}
    for scenario in ("network", "http500", "nomatch"):
        js = DOM_STUB + esc + "\nmk('train-detail-fares-row'); mk('trainTravelDate', {value: '2026-12-20'});\n" + script + f"""
          (async () => {{
            const sc = {json.dumps(scenario)};
            globalThis.fetch = async () => {{
              if (sc === 'network') throw new Error('offline');
              if (sc === 'http500') return {{ ok: false, status: 500, json: async () => ({{}}) }};
              return {{ ok: true, json: async () => ({{ trains: {{}} }}) }};
            }};
            await loadTrainFares();
            console.log(JSON.stringify({{ html: _els['train-detail-fares-row'].innerHTML }}));
          }})();
        """
        results[scenario] = _node(js)["html"]
    for scenario, html in results.items():
        assert "Querying" not in html, scenario
    assert "Fare unavailable" in results["network"] and "Retry" in results["network"]
    assert "HTTP 500" in results["http500"] and "Fare unavailable" in results["http500"]
    assert "Fare unavailable" in results["nomatch"]


@pytest.mark.asyncio
async def test_fe06_route_trains_live_fares_never_stay_loading(client):
    r = await client.get("/railway-timetable/trains-from-new-delhi-to-mumbai-central.html")
    assert r.status_code == 200
    script = re.search(r"(async function fetchLiveApiFares\(\) \{.*?\n  \})\n", r.text, re.S).group(1)
    esc = re.search(r"(function _escRailHtml\(val\) \{.*?\n    \})", r.text, re.S).group(1)
    js = DOM_STUB + esc + """
      const cells = [mk('api-cell-1'), mk('api-cell-2')];
      _qsa['.api-fares-cell'] = cells;
    """ + script + """
      (async () => {
        globalThis.fetch = async () => { throw new Error('offline'); };
        await fetchLiveApiFares();
        console.log(JSON.stringify(cells.map(c => c.innerHTML)));
      })();
    """
    out = _node(js)
    assert all("Loading" not in h and "Fare unavailable" in h and "Retry" in h for h in out)


@pytest.mark.asyncio
@pytest.mark.parametrize("path,date_input", [
    ("/railway-timetable/12951.html", "trainTravelDate"),
    ("/railway-timetable/trains-from-new-delhi-to-mumbai-central.html", "travelDateInput"),
])
async def test_fe06_railway_default_date_is_ist_today(client, path, date_input):
    r = await client.get(path, follow_redirects=True)
    assert r.status_code == 200 and f'id="{date_input}"' in r.text
    assert "Date.now() + 330 * 60000" in r.text
    assert "const today = new Date().toISOString().split('T')[0];" not in r.text


# --------------------------------------------------------------------------- #
# Cache busting: pages load the updated scripts
# --------------------------------------------------------------------------- #
def test_phase4_script_versions_bumped():
    # every page loads the same (current) version of each changed script
    seen = {}
    for page in ("buses.html", "city-buses.html", "flight-search.html", "flights.html", "trains.html", "hotels.html"):
        html = _read(f"frontend/{page}")
        for m in re.finditer(r'js/(app|flight_search|hotels)\.js\?v=([^"\']+)', html):
            seen.setdefault(m.group(1), set()).add(m.group(2))
    assert all(len(v) == 1 for v in seen.values()), seen
    assert seen["hotels"] == {"20261211_p4"}
    assert seen["app"] == {"20261216_booking"} and seen["flight_search"] == {"20261216_booking"}
