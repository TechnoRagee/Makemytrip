"""
Regression tests for Phase 3 of Developer_Pending_Fixes_Report.pdf.
SEC-03: session-bound CSRF token + mandatory Origin/Referer on cookie-authenticated mutations.
"""

import re
from pathlib import Path

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from flight_aggregator.api.dependencies import CSRF_HEADER_NAME, compute_admin_csrf_token, require_admin_user
from flight_aggregator.core.config import settings
from flight_aggregator.core.security import create_admin_access_token

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://testserver"
CSRF_USER, CSRF_PASS = "pytest-csrf-user", "PytestCsrf9Pass"


@pytest.fixture(scope="module")
def csrf_app():
    from flight_aggregator.api.app import create_app
    from flight_aggregator.services.auth_service import AuthService

    AuthService.create_or_update_admin(username=CSRF_USER, plain_password=CSRF_PASS, role="viewer")
    app = create_app()

    @app.post("/api/v1/admin/_pytest_csrf_probe")
    async def _probe(_u: dict = Depends(require_admin_user)):
        return {"ok": True}

    @app.get("/api/v1/admin/_pytest_csrf_probe")
    async def _probe_get(_u: dict = Depends(require_admin_user)):
        return {"ok": True}

    with TestClient(app) as c:
        yield c


def _admin_session():
    from flight_aggregator.core.db_helper import get_db_connection

    with get_db_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, username, role, token_version FROM admin_users WHERE username = ?", (CSRF_USER,))
        r = cur.fetchone()
    return create_admin_access_token(
        user_id=int(r["id"]), username=r["username"], role=r["role"], token_version=int(r["token_version"])
    )


def _post(client, session, headers):
    client.cookies.clear()
    return client.post(
        "/api/v1/admin/_pytest_csrf_probe", cookies={settings.ADMIN_COOKIE_NAME: session}, headers=headers
    )


def test_sec03_valid_origin_and_token_allowed(csrf_app):
    s = _admin_session()
    assert _post(csrf_app, s, {"Origin": ORIGIN, CSRF_HEADER_NAME: compute_admin_csrf_token(s)}).status_code == 200


def test_sec03_same_origin_referer_without_origin_allowed(csrf_app):
    s = _admin_session()
    r = _post(csrf_app, s, {"Referer": f"{ORIGIN}/admin", CSRF_HEADER_NAME: compute_admin_csrf_token(s)})
    assert r.status_code == 200


@pytest.mark.parametrize("case", [
    "no_origin_or_referer", "null_origin", "cross_origin", "missing_token", "wrong_token",
    "token_of_other_session", "cross_site_fetch",
])
def test_sec03_cookie_mutation_rejected(csrf_app, case):
    s = _admin_session()
    other = create_admin_access_token(user_id=999999, username="someone-else", role="admin", token_version=1)
    good = compute_admin_csrf_token(s)
    headers = {
        "no_origin_or_referer": {CSRF_HEADER_NAME: good},
        "null_origin": {"Origin": "null", CSRF_HEADER_NAME: good},
        "cross_origin": {"Origin": "https://attacker.example", CSRF_HEADER_NAME: good},
        "missing_token": {"Origin": ORIGIN},
        "wrong_token": {"Origin": ORIGIN, CSRF_HEADER_NAME: "0" * 64},
        "token_of_other_session": {"Origin": ORIGIN, CSRF_HEADER_NAME: compute_admin_csrf_token(other)},
        "cross_site_fetch": {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site", CSRF_HEADER_NAME: good},
    }[case]
    r = _post(csrf_app, s, headers)
    assert r.status_code == 403, r.text
    assert "CSRF" in r.json()["detail"]


def test_sec03_safe_methods_need_no_token(csrf_app):
    s = _admin_session()
    csrf_app.cookies.clear()
    r = csrf_app.get("/api/v1/admin/_pytest_csrf_probe", cookies={settings.ADMIN_COOKIE_NAME: s})
    assert r.status_code == 200


def test_sec03_bearer_only_clients_unaffected(csrf_app):
    s = _admin_session()
    csrf_app.cookies.clear()
    r = csrf_app.post("/api/v1/admin/_pytest_csrf_probe", headers={"Authorization": f"Bearer {s}"})
    assert r.status_code == 200


def test_sec03_token_is_session_bound_and_secret_keyed():
    a, b = compute_admin_csrf_token("session-a"), compute_admin_csrf_token("session-b")
    assert a != b and len(a) == 64 and re.fullmatch(r"[0-9a-f]{64}", a)
    assert compute_admin_csrf_token("session-a") == a  # deterministic per session


def test_sec03_login_sets_csrf_cookie_me_refreshes_logout_clears(csrf_app):
    csrf_app.cookies.clear()
    r = csrf_app.post(
        "/api/v1/admin/auth/login", json={"username": CSRF_USER, "password": CSRF_PASS}, headers={"Origin": ORIGIN}
    )
    assert r.status_code == 200, r.text
    session = r.cookies.get(settings.ADMIN_COOKIE_NAME)
    csrf = r.cookies.get(settings.ADMIN_CSRF_COOKIE_NAME)
    assert session and csrf == compute_admin_csrf_token(session)
    set_cookie = " ".join(r.headers.get_list("set-cookie"))
    assert re.search(rf"{settings.ADMIN_CSRF_COOKIE_NAME}=[0-9a-f]+;[^,]*SameSite=strict", set_cookie, re.I)
    assert not re.search(rf"{settings.ADMIN_CSRF_COOKIE_NAME}=[^;]+;[^,]*HttpOnly", set_cookie, re.I)

    me = csrf_app.get("/api/v1/admin/auth/me")
    assert me.status_code == 200 and me.cookies.get(settings.ADMIN_CSRF_COOKIE_NAME) == csrf

    # Logout without token is refused (forced-logout CSRF), with token it succeeds and clears both cookies
    assert csrf_app.post("/api/v1/admin/auth/logout", headers={"Origin": ORIGIN}).status_code == 403
    out = csrf_app.post("/api/v1/admin/auth/logout", headers={"Origin": ORIGIN, CSRF_HEADER_NAME: csrf})
    assert out.status_code == 200
    cleared = " ".join(out.headers.get_list("set-cookie"))
    assert f'{settings.ADMIN_COOKIE_NAME}="";' in cleared or f"{settings.ADMIN_COOKIE_NAME}=;" in cleared
    assert f'{settings.ADMIN_CSRF_COOKIE_NAME}="";' in cleared or f"{settings.ADMIN_CSRF_COOKIE_NAME}=;" in cleared


def test_sec03_cross_origin_login_rejected(csrf_app):
    csrf_app.cookies.clear()
    r = csrf_app.post(
        "/api/v1/admin/auth/login", json={"username": CSRF_USER, "password": CSRF_PASS},
        headers={"Origin": "https://attacker.example"},
    )
    assert r.status_code == 403


# --------------------------------------------------------------------------- #
# SEC-06 - no Jinja/JS injection; data-derived HTML escaped; no inline onclick strings
# --------------------------------------------------------------------------- #
import json
import shutil
import subprocess

from jinja2 import Environment

TPL = ROOT / "backend" / "src" / "flight_aggregator" / "templates"
EVIL = 'x"\'`${alert(1)}</script><script>alert(2)</script>\\'


def _snippet(rel: str, start: str, end: str) -> str:
    text = (TPL / rel).read_text(encoding="utf-8")
    i = text.index(start)
    return text[i:text.index(end, i) + len(end)]


def _render(rel, start, end, **ctx) -> str:
    # autoescape=True mirrors the app's Jinja2Templates environment for .html templates
    return Environment(autoescape=True).from_string(_snippet(rel, start, end)).render(**ctx)


def _assert_no_script_breakout(out: str):
    assert "</script><script>" not in out
    assert "<script>alert" not in out


def _node(js: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    return subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30, check=True).stdout.strip()


def test_sec06_route_detail_js_values_are_json_encoded():
    o = {"city": EVIL, "iata_code": "DEL", "name": EVIL, "latitude": None, "longitude": 77.1}
    d = {"city": "Mumbai", "iata_code": "BOM", "name": "CSMIA", "latitude": 19.08, "longitude": 72.86}
    out = _render("flight_schedule/route_detail.html", "const origLat", "isFinite(v));",
                  origin_airport=o, destination_airport=d)
    _assert_no_script_breakout(out)
    assert "const origLat = null;" in out  # was a JS syntax error ("None")
    # The rendered declarations are valid JS and yield the exact original values
    got = json.loads(_node(out + "\nconsole.log(JSON.stringify([origLat, origCity, origName, destLat]));"))
    assert got == [None, EVIL, EVIL, 19.08]


def test_sec06_route_detail_popups_escape_and_handle_missing_coords():
    src = _snippet("flight_schedule/route_detail.html", "function escHtml", "\n  }\n")
    assert "escHtml(origCity)" in (TPL / "flight_schedule/route_detail.html").read_text(encoding="utf-8")
    js = src + f"\nconsole.log(escHtml({json.dumps(EVIL)}));"
    escaped = _node(js)
    assert "<" not in escaped and ">" not in escaped and '"' not in escaped and "`" not in escaped
    page = (TPL / "flight_schedule/route_detail.html").read_text(encoding="utf-8")
    assert "if (!hasRouteCoords)" in page
    assert "{{ origin_airport.name }}`" not in page and "<br>{{" not in page


def test_sec06_train_schedule_js_values_are_json_encoded():
    out = _render("railway_timetable/train_schedule.html", "const trainno", "&quota=",
                  train={"trainno": EVIL, "origin": EVIL, "destination": "NDLS"})
    _assert_no_script_breakout(out)
    assert "'{{" not in (TPL / "railway_timetable/train_schedule.html").read_text(encoding="utf-8")
    first_line = out.splitlines()[0]
    assert json.loads(_node(first_line + "\nconsole.log(JSON.stringify(trainno));")) == EVIL


def test_sec06_route_trains_live_fare_url_values_are_json_encoded():
    out = _render("railway_timetable/route_trains.html", "const url = `/api/railway-timetable/live-fares", "`;",
                  source_slug=EVIL, dest_slug="mumbai", source="x", destination="Mumbai")
    _assert_no_script_breakout(out)
    js = "const travelDate='2026-12-20', quota='GN';\n" + out + "\nconsole.log(url);"
    url = _node(js)
    from urllib.parse import parse_qs, urlsplit
    assert parse_qs(urlsplit(url).query)["origin"] == [EVIL]


def test_sec06_route_trains_json_ld_is_valid_with_hostile_url_values():
    out = _render("railway_timetable/route_trains.html", '<script type="application/ld+json">', "</script>",
                  source=EVIL, destination='Mum"bai\\', source_slug='a"b', dest_slug="c\\d", train_count=3)
    body = out[out.index(">") + 1: out.rindex("</script>")]
    data = json.loads(body)  # was invalid JSON / injectable before
    page = data["@graph"][0]
    assert page["name"] == f"Trains from {EVIL} to Mum\"bai\\ - Railway Time Table"
    assert data["@graph"][1]["itemListElement"][2]["name"] == f"{EVIL} to Mum\"bai\\"
    assert "</script><script>" not in body


def test_sec06_bus_route_popup_escapes_station_names():
    out = _render("dtc_bus/buses.html", "const stops", "let map, polyline;",
                  bus_data={"routes": [{"stops": [{"station": EVIL, "sequence": 1, "lat": 1, "long": 2}]}]},
                  operator_name="DTC", bus_no_upper=EVIL)
    _assert_no_script_breakout(out)
    res = json.loads(_node(out + "\nconsole.log(JSON.stringify([escHtml(stops[0].station), busPopupLabel]));"))
    assert "<" not in res[0] and "`" not in res[0] and res[1] == f"DTC Bus {EVIL}"
    page = (TPL / "dtc_bus/buses.html").read_text(encoding="utf-8")
    assert "${stop.station}" not in page and "${escHtml(stop.station)}" in page
    assert '${"{{ bus_no_upper }}"}' not in page


def test_sec06_frontend_has_no_string_interpolated_inline_handlers():
    admin_js = (ROOT / "frontend/js/admin.js").read_text(encoding="utf-8")
    hotel_city = (ROOT / "frontend/hotel-city.html").read_text(encoding="utf-8")
    app_js = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")
    # Across the whole frontend: a string interpolated into an inline handler's JS string must go
    # through a JS-then-HTML escaper (_escJsArg / _fsEscJsArg); anything else is a breakout vector.
    unsafe = re.compile(r"""on\w+="[^"]*'\$\{(?!_escJsArg\(|_fsEscJsArg\()""")
    offenders = []
    for path in list((ROOT / "frontend").glob("*.html")) + list((ROOT / "frontend" / "js").glob("*.js")):
        if "backup" in path.name:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if unsafe.search(line):
                offenders.append(f"{path.name}:{n}")
    assert not offenders, f"string-interpolated inline handlers without JS escaping: {offenders}"
    assert ".addEventListener('click', () => this.openEditModal(pkValue))" in admin_js
    assert "filterCategory(btn.dataset.category, btn)" in hotel_city
    assert "/hotels/${m.stateslug" not in hotel_city  # popup link now encodeURIComponent'd
    assert "${_escHtml(item.provider_name)} (${_escHtml(item.service_identifier)})" in app_js


# --------------------------------------------------------------------------- #
# SEC-05 - production refuses insecure default secrets
# --------------------------------------------------------------------------- #
def _settings(**kw):
    from flight_aggregator.core.config import Settings

    return Settings(_env_file=None, **kw)


SECURE = dict(
    SECRET_KEY="k" * 48, API_KEYS="a" * 40, ADMIN_COOKIE_SECURE=True, DEBUG=False,
    MYSQL_PASSWORD="S3cure-DB-Pass!", MOCK_DATA_ENABLED=False,
)


def test_sec05_production_with_defaults_refuses_to_start():
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as exc:
        _settings(APP_ENV="production")
    msg = str(exc.value)
    for fragment in ("SECRET_KEY", "API_KEYS", "dev-api-key-123", "ADMIN_COOKIE_SECURE", "MYSQL_PASSWORD"):
        assert fragment in msg


@pytest.mark.parametrize("override,fragment", [
    ({"SECRET_KEY": "change-this-secret-key-in-production-min-32-chars-long"}, "SECRET_KEY"),
    ({"API_KEYS": "good-key-" + "x" * 30 + ",dev-api-key-123"}, "dev-api-key-123"),
    ({"ADMIN_COOKIE_SECURE": False}, "ADMIN_COOKIE_SECURE"),
    ({"DEBUG": True}, "DEBUG"),
    ({"MYSQL_PASSWORD": "root"}, "MYSQL_PASSWORD"),
    ({"MOCK_DATA_ENABLED": True}, "MOCK_DATA_ENABLED"),
])
def test_sec05_each_insecure_setting_blocks_production(override, fragment):
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match=fragment):
        _settings(APP_ENV="production", **{**SECURE, **override})


def test_sec05_secure_production_config_starts():
    s = _settings(APP_ENV="production", **SECURE)
    assert s.is_production and s.production_config_problems() == []


def test_sec05_development_defaults_still_allowed():
    s = _settings(APP_ENV="development")
    assert not s.is_production and s.production_config_problems()  # problems reported, not fatal


def test_sec03_frontend_sends_token_on_all_cookie_mutations():
    admin_js = (ROOT / "frontend" / "js" / "admin.js").read_text(encoding="utf-8")
    app_js = (ROOT / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
    # central helper adds the header for every non-safe method
    assert re.search(r"if \(!\['GET', 'HEAD', 'OPTIONS'\]\.includes\(method\)\)\s*\{\s*headers\.set\('X-CSRF-Token'", admin_js)
    # the only raw fetch writes in admin.js (logout) also send it
    assert "'X-CSRF-Token': this.getCsrfToken()" in admin_js
    # public-page admin refresh trigger sends it
    refresh = app_js[app_js.index("async function triggerAdminRefresh"):][:900]
    assert '"X-CSRF-Token"' in refresh
