"""
HTTP caching (Cache-Control + ETag/304) for the public website. Runs against the app on the
isolated test database (see conftest.py).
"""
import pytest

from flight_aggregator.core.config import settings

ONE_YEAR = f"public, max-age={settings.HTTP_CACHE_VERSIONED_MAX_AGE}, immutable"
HTML_POLICY = f"public, max-age={settings.HTTP_CACHE_HTML_MAX_AGE}, stale-while-revalidate={settings.HTTP_CACHE_HTML_STALE_SECONDS}"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    # These tests make many requests from the same test client; don't spend the shared
    # per-IP rate-limit budget that later suites (e.g. the security audit) rely on.
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


async def _get(client, path, **headers):
    return await client.get(path, headers=headers)


@pytest.mark.asyncio
@pytest.mark.parametrize("path,expected", [
    ("/js/app.js?v=20261216_booking", ONE_YEAR),
    ("/js/app.js", f"public, max-age={settings.HTTP_CACHE_SCRIPT_MAX_AGE}, must-revalidate"),
    ("/css/style.css", f"public, max-age={settings.HTTP_CACHE_SCRIPT_MAX_AGE}, must-revalidate"),
    ("/assets/Logo.png", f"public, max-age={settings.HTTP_CACHE_STATIC_MAX_AGE}"),
    ("/flight-schedule/", HTML_POLICY),
    ("/flight-schedule/delhi-mumbai.html", HTML_POLICY),
    ("/hotels.html", HTML_POLICY),
    ("/dtc-bus-route/", HTML_POLICY),
    ("/sitemap.xml", f"public, max-age={settings.HTTP_CACHE_FEED_MAX_AGE}"),
    ("/robots.txt", f"public, max-age={settings.HTTP_CACHE_FEED_MAX_AGE}"),
    ("/api/city-bus/autocomplete/stops?city=Delhi&q=kash", f"public, max-age={settings.HTTP_CACHE_PUBLIC_API_MAX_AGE}"),
    ("/api/railway-timetable/live-fares?origin=NDLS&destination=MMCT", f"public, max-age={settings.HTTP_CACHE_PUBLIC_API_MAX_AGE}"),
])
async def test_public_responses_get_cache_policy(client, path, expected):
    r = await _get(client, path)
    assert r.status_code == 200, path
    assert r.headers["cache-control"] == expected
    assert "Accept-Encoding" in r.headers.get("vary", "")
    assert "no-store" not in r.headers["cache-control"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/flight-schedule/delhi-mumbai.html", "/hotels.html", "/js/app.js?v=x", "/sitemap.xml",
                                  "/api/city-bus/autocomplete/stops?city=Delhi&q=kash"])
async def test_revalidation_returns_304_without_body(client, path):
    first = await _get(client, path)
    etag = first.headers.get("etag")
    assert etag, path
    again = await _get(client, path, **{"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""
    assert again.headers["etag"] == etag and again.headers.get("cache-control")
    changed = await _get(client, path, **{"If-None-Match": 'W/"something-else"'})
    assert changed.status_code == 200 and changed.content == first.content


@pytest.mark.asyncio
async def test_pages_kept_one_year_and_refreshed_in_background(client):
    assert settings.HTTP_CACHE_HTML_STALE_SECONDS == 31536000
    for path in ("/flight-schedule/delhi-mumbai.html", "/railway-timetable/", "/hotels.html", "/dtc-bus-route/"):
        r = await _get(client, path)
        cc = r.headers["cache-control"]
        assert "stale-while-revalidate=31536000" in cc and "must-revalidate" not in cc and "immutable" not in cc, (path, cc)


@pytest.mark.asyncio
async def test_html_etag_is_stable_and_weak(client):
    a = await _get(client, "/flight-schedule/delhi-mumbai.html")
    b = await _get(client, "/flight-schedule/delhi-mumbai.html")
    assert a.headers["etag"] == b.headers["etag"] and a.headers["etag"].startswith('W/"')


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/health", "/flight-schedule/no-such-route-xyz.html", "/api/v1/flights/search?origin=DEL"])
async def test_private_errors_and_api_are_not_cached(client, path):
    r = await _get(client, path)
    assert "no-store" in r.headers.get("cache-control", ""), (path, r.status_code)
    assert "etag" not in r.headers or r.status_code == 200 and "no-store" in r.headers["cache-control"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/admin/login", "/admin-login.html"])
async def test_admin_pages_never_cached(client, path):
    r = await _get(client, path)
    cc = r.headers.get("cache-control", "")
    assert "no-store" in cc and "private" in cc and "public" not in cc
    again = await _get(client, path, **{"If-None-Match": r.headers.get("etag", '"x"')})
    assert again.status_code != 304


@pytest.mark.asyncio
async def test_requests_with_credentials_or_non_get_are_not_public(client):
    r = await _get(client, "/api/city-bus/autocomplete/stops?city=Delhi&q=kash", Authorization="Bearer abc")
    assert r.headers["cache-control"] == "private, no-store"
    r = await client.post("/api/v1/public/token")
    assert "no-store" in r.headers.get("cache-control", "")


@pytest.mark.asyncio
async def test_permanent_redirects_cached_briefly(client):
    r = await client.get("/flights.html", follow_redirects=False)
    assert r.status_code == 301
    assert r.headers["cache-control"] == f"public, max-age={settings.HTTP_CACHE_REDIRECT_MAX_AGE}"


@pytest.mark.asyncio
async def test_caching_can_be_switched_off(client, monkeypatch):
    monkeypatch.setattr(settings, "HTTP_CACHE_ENABLED", False)
    r = await _get(client, "/flight-schedule/delhi-mumbai.html")
    assert r.headers["cache-control"] == "no-cache, no-store, must-revalidate"


def test_policy_unit_cases():
    from starlette.requests import Request
    from starlette.responses import Response
    from flight_aggregator.core.http_cache import cache_control_for

    def req(path, query=b"", method="GET", headers=()):
        return Request({"type": "http", "method": method, "path": path, "query_string": query,
                        "headers": [(k.encode(), v.encode()) for k, v in headers]})

    html = lambda **kw: Response("x", media_type="text/html", **kw)  # noqa: E731
    assert cache_control_for(req("/x.html"), html(headers={"cache-control": "no-store"})) is None  # route decides
    assert cache_control_for(req("/x.html"), html(headers={"set-cookie": "a=b"})) == "private, no-store"
    assert cache_control_for(req("/x.html"), html(status_code=500)) == "no-store"
    assert cache_control_for(req("/x.html"), html(status_code=302)) == "no-store"
    assert cache_control_for(req("/x.html", method="POST"), html()) == "no-store"
    assert cache_control_for(req("/img/a.png", b"v=3"), Response(b"", media_type="image/png")) == ONE_YEAR
    assert cache_control_for(req("/api/v1/trains/search"), Response("{}", media_type="application/json")) == "no-store"
