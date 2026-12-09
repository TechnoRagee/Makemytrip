"""
Test suite for DTC Bus Routes and SEO SSR endpoints.
"""

import pytest
from fastapi.testclient import TestClient
from flight_aggregator.api.app import app

client = TestClient(app)


def test_dtc_bus_index_page():
    """Verify master DTC bus directory SSR page and meta tags."""
    response = client.get("/dtc-bus-route/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    html = response.text
    assert "<title>DTC Bus Route List Delhi: Routes, Numbers, Map & Timings</title>" in html
    assert "All Delhi DTC Bus Routes" in html
    assert "/dtc-bus-route/route-for-gl90.html" in html


def test_dtc_bus_index_html_alias():
    """Verify /dtc-bus-route/index.html matches directory."""
    response = client.get("/dtc-bus-route/index.html")
    assert response.status_code == 200
    assert "<title>DTC Bus Route List Delhi: Routes, Numbers, Map & Timings</title>" in response.text


def test_dtc_bus_single_route_seo_meta():
    """Verify dynamic meta tags and stops rendering for a specific route (GL90)."""
    response = client.get("/dtc-bus-route/route-for-gl90.html")
    assert response.status_code == 200
    html = response.text
    # Exact legacy meta criteria
    assert "<title>DTC GL90 Bus Route | Route of GL90 DTC Bus Number</title>" in html
    assert 'content="Get GL90 DTC bus route, number, timings and schedule.' in html
    assert 'content="GL90 bus route, GL90 DTC bus number, GL90 bus timings, GL90 bus schedule"' in html
    assert "DTC GL90 Bus Route" in html
    # Verify stops appear
    assert "Regal" in html
    assert "Rohini Sector 16" in html
    assert "City Buses Explorer" in html


def test_dtc_bus_from_to_search():
    """Verify from-to bus search page."""
    response = client.get("/dtc-bus-route/bus-from-kashmiri-gate-to-anand-vihar.html")
    assert response.status_code == 200
    html = response.text
    assert "DTC Bus Schedule From Kashmiri Gate To Anand Vihar" in html
    assert "Direct & Transit Connections" in html
    assert "City Buses Explorer" in html


def test_dtc_bus_sitemap_xml():
    """Verify XML sitemap generation."""
    response = client.get("/dtc-bus-route/dtc-bus-route-sitemap.xml")
    assert response.status_code == 200
    assert "application/xml" in response.headers["content-type"]
    xml = response.text
    assert "<?xml version=" in xml
    assert "<loc>https://www.mapsofindia.com/dtc-bus-route/</loc>" in xml
    assert "route-for-gl90.html" in xml


def test_dtc_bus_autocomplete_apis():
    """Verify interactive autocomplete endpoints."""
    # Stops autocomplete
    res_stops = client.get("/api/dtc-bus/autocomplete/stops?q=Kashmiri")
    assert res_stops.status_code == 200
    stops_data = res_stops.json()
    assert isinstance(stops_data, list)
    assert any("Kashmiri Gate" in s for s in stops_data)

    # Buses autocomplete
    res_buses = client.get("/api/dtc-bus/autocomplete/buses?q=GL90")
    assert res_buses.status_code == 200
    buses_data = res_buses.json()
    assert isinstance(buses_data, list)
    assert any(b["bus_no"] == "GL90" for b in buses_data)
