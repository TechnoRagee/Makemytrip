"""
Test suite for Flight Schedule SSR endpoints and autocomplete APIs.
Verifies 100% SEO parity, Maps of India layout, route timetables, and airport guides.
"""

import re

import pytest
from fastapi.testclient import TestClient
from flight_aggregator.api.app import create_app

app = create_app()
client = TestClient(app)


def test_flight_schedule_index_page():
    """Verify master Flight Schedule directory SSR page and meta tags."""
    response = client.get("/flight-schedule/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    html = response.text
    assert "<title>Flight schedule of air india,jet airways, indigo, spicejet, Go Air, Akasa Air | Maps of India</title>" in html
    assert "Popular Domestic Flight Routes" in html
    assert "Commercial Airport Directory" in html
    assert "/flight-schedule/delhi-mumbai.html" in html
    # Check 1220px footer width
    assert "width: 1220px;" in html


def test_flight_schedule_index_html_alias():
    """Verify /flight-schedule/index.html matches directory."""
    response = client.get("/flight-schedule/index.html")
    assert response.status_code == 200
    assert "<title>Flight schedule of air india,jet airways, indigo, spicejet, Go Air, Akasa Air | Maps of India</title>" in response.text


def test_flight_schedule_route_detail():
    """Verify city-pair flight schedule page (delhi-mumbai.html)."""
    response = client.get("/flight-schedule/delhi-mumbai.html")
    assert response.status_code == 200
    html = response.text
    # Meta & Title (title/description are generated from the route's live flight data)
    assert "<title>Delhi to Mumbai Flights: Schedule, Timings &amp; Airlines</title>" in html
    assert re.search(r'<meta name="description" content="\d+ flights from Delhi \(DEL\) to Mumbai \(BOM\) by [^"]+">', html)
    assert 'content="Delhi to Mumbai flight schedule, Delhi to Mumbai flights, Delhi to Mumbai flight timings, Flights from Delhi to Mumbai"' in html
    assert '<link rel="canonical" href="https://www.mapsofindia.com/flight-schedule/delhi-mumbai.html">' in html
    assert "Delhi to Mumbai Flight Schedule: Timings, Airlines &amp; Flight Numbers" in html
    assert "DEL" in html
    assert "BOM" in html
    # Timetable table
    assert "All Scheduled Flights" in html
    assert "IndiGo" in html or "Air India" in html
    # Return journey link
    assert "/flight-schedule/mumbai-delhi.html" in html
    # Origin & Destination airport info cards
    assert "Indira Gandhi International Airport" in html
    assert "Chhatrapati Shivaji Maharaj International Airport" in html
    # Modal map
    assert "openFlightMapModal" in html
    assert "modal-open" in html


def test_flight_schedule_from_city():
    """Verify outbound flight departures for a single city hub."""
    response = client.get("/flight-schedule/delhi-flight-schedule.html")
    assert response.status_code == 200
    html = response.text
    assert "<title>Flights from Delhi: Routes, Airlines &amp; Schedule</title>" in html
    assert "Flights from Delhi: Routes and Flight Schedule" in html
    # a departures page must canonicalise to itself, not to the arrivals page flights-to-delhi.html
    assert '<link rel="canonical" href="https://www.mapsofindia.com/flight-schedule/delhi-flight-schedule.html">' in html
    assert '<meta property="og:url" content="https://www.mapsofindia.com/flight-schedule/delhi-flight-schedule.html">' in html
    assert 'flights-to-delhi.html">' not in html
    assert "Flights to Delhi: Routes and Flight Schedule" not in html
    assert re.search(r'<meta name="description" content="Direct flights from Delhi \(DEL\) to \d+ cities', html)
    assert "DEL" in html
    assert "Indira Gandhi International Airport" in html
    assert "Mumbai" in html
    assert "Full Timetable &amp; Airport Info ➔" in html


def test_flight_schedule_to_city():
    """Verify inbound flight arrivals for a single city hub."""
    response = client.get("/flight-schedule/flights-to-mumbai.html")
    assert response.status_code == 200
    html = response.text
    assert "<title>Flights to Mumbai: Routes, Airlines &amp; Schedule</title>" in html
    assert "Flights to Mumbai: Routes and Flight Schedule" in html
    assert '<link rel="canonical" href="https://www.mapsofindia.com/flight-schedule/flights-to-mumbai.html">' in html
    assert "BOM" in html
    assert "Chhatrapati Shivaji Maharaj International Airport" in html
    assert "Delhi" in html


def test_flight_schedule_sitemap_xml():
    """Verify XML sitemap generation for flight schedules."""
    response = client.get("/flight-schedule/flight-schedule-sitemap.xml")
    assert response.status_code == 200
    assert "application/xml" in response.headers["content-type"]
    xml = response.text
    assert "<loc>https://www.mapsofindia.com/flight-schedule/</loc>" in xml
    assert "<loc>https://www.mapsofindia.com/flight-schedule/delhi-mumbai.html</loc>" in xml
    assert "<loc>https://www.mapsofindia.com/flight-schedule/delhi-flight-schedule.html</loc>" in xml
    assert "<loc>https://www.mapsofindia.com/flight-schedule/flights-to-mumbai.html</loc>" in xml


def test_flight_schedule_autocomplete_airports():
    """Verify live airport search autocomplete API."""
    response = client.get("/api/flight-schedule/autocomplete/airports?q=del")
    assert response.status_code == 200
    data = response.json()
    assert len(data) > 0
    assert any(item["iata"] == "DEL" and item["city"] == "Delhi" for item in data)


def test_flight_schedule_json_api():
    """Verify JSON schedule query API."""
    response = client.get("/api/flight-schedule/schedule?source=delhi&destination=mumbai")
    assert response.status_code == 200
    data = response.json()
    assert data["origin_airport"]["city"] == "Delhi"
    assert data["destination_airport"]["city"] == "Mumbai"
    assert len(data["flights"]) > 0


def test_flight_schedule_404_invalid_route():
    """Verify 404 for invalid route."""
    response = client.get("/flight-schedule/invalidcityxyz-nonexistentabc.html")
    assert response.status_code == 404
