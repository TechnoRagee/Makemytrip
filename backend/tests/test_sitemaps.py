"""
Verification tests for root Sitemap Index (/sitemap.xml), /robots.txt,
and dedicated XML sitemaps for every website section.
"""

import xml.etree.ElementTree as ET
from fastapi.testclient import TestClient
from flight_aggregator.api.app import app

NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def test_root_sitemap_index_and_all_section_xmls():
    client = TestClient(app, base_url="http://localhost:8000")

    # 1. Master sitemap index
    idx_res = client.get("/sitemap.xml")
    assert idx_res.status_code == 200
    assert "application/xml" in idx_res.headers["content-type"]

    root = ET.fromstring(idx_res.text)
    assert root.tag.endswith("sitemapindex")
    locs = [el.text for el in root.findall("sm:sitemap/sm:loc", NS)]

    expected_sections = [
        "http://localhost:8000/main/sitemap.xml",
        "http://localhost:8000/flight-schedule/sitemap.xml",
        "http://localhost:8000/railway-timetable/sitemap.xml",
        "http://localhost:8000/hotels/sitemap.xml",
        "http://localhost:8000/buses/sitemap.xml",
        "http://localhost:8000/dtc-bus-route/sitemap.xml",
        "http://localhost:8000/best-bus-route/sitemap.xml",
        "http://localhost:8000/bmtc-bus-route/sitemap.xml",
        "http://localhost:8000/mtc-bus-route/sitemap.xml",
    ]
    assert locs == expected_sections

    # 2. Fetch and validate XML structure and URL counts of every referenced section file
    counts = {}
    for loc in locs:
        path = loc.replace("http://localhost:8000", "")
        sec_res = client.get(path)
        assert sec_res.status_code == 200, f"Section sitemap failed: {path}"
        assert "application/xml" in sec_res.headers["content-type"]
        sec_root = ET.fromstring(sec_res.text)
        assert sec_root.tag.endswith("urlset")
        urls = [el.text for el in sec_root.findall("sm:url/sm:loc", NS)]
        assert len(urls) > 0
        assert all(u.startswith("http://localhost:8000/") for u in urls)
        assert len(urls) == len(set(urls)), f"Duplicate URLs found in {path}"
        counts[path] = len(urls)

    assert counts["/main/sitemap.xml"] >= 10
    assert counts["/flight-schedule/sitemap.xml"] >= 300
    assert counts["/railway-timetable/sitemap.xml"] >= 5000
    assert counts["/hotels/sitemap.xml"] >= 1
    assert counts["/buses/sitemap.xml"] >= 6
    assert counts["/dtc-bus-route/sitemap.xml"] >= 800
    assert counts["/best-bus-route/sitemap.xml"] >= 30
    assert counts["/bmtc-bus-route/sitemap.xml"] >= 30
    assert counts["/mtc-bus-route/sitemap.xml"] >= 30

    # 3. Verify legacy named sitemap aliases stay synchronized
    assert client.get("/flight-schedule/flight-schedule-sitemap.xml").text == client.get("/flight-schedule/sitemap.xml").text
    assert client.get("/dtc-bus-route/dtc-bus-route-sitemap.xml").text == client.get("/dtc-bus-route/sitemap.xml").text
    assert client.get("/railway-timetable/railway-timetable-sitemap.xml").text == client.get("/railway-timetable/sitemap.xml").text

    # 4. Verify robots.txt references master sitemap
    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Sitemap: http://localhost:8000/sitemap.xml" in robots.text


def test_default_canonical_domain_fallback_for_testserver():
    default_client = TestClient(app)
    res = default_client.get("/flight-schedule/flight-schedule-sitemap.xml")
    assert res.status_code == 200
    assert "<loc>https://www.mapsofindia.com/flight-schedule/</loc>" in res.text
