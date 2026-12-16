"""
Tests for Railway Timetable SSR pages and JSON APIs.
"""

import pytest
from fastapi.testclient import TestClient

from flight_aggregator.api.app import create_app


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_railway_timetable_index(client):
    """Test the Master Railway Timetable Hub page."""
    response = client.get("/railway-timetable/")
    assert response.status_code == 200
    assert "Indian Railways Time Table" in response.text
    assert "Rajdhani Express" in response.text
    assert "Shatabdi Express" in response.text
    assert "Duronto Express" in response.text
    assert "Garib Rath" in response.text


def test_railway_timetable_route_schedule(client):
    """Test the route trains list between New Delhi and Mumbai Central."""
    response = client.get("/railway-timetable/trains-from-new-delhi-to-mumbai-central.html")
    assert response.status_code == 200
    assert "NEW DELHI" in response.text or "New Delhi" in response.text
    assert "MUMBAI CENTRAL" in response.text or "Mumbai Central" in response.text
    assert "12952" in response.text  # Mumbai Rajdhani reverse
    assert "Running Days" in response.text


def test_railway_timetable_train_halts(client):
    """Test full halt schedule for Mumbai Rajdhani (12951)."""
    response = client.get("/railway-timetable/mumbai-central-to-new-delhi-route-of-mumbai-rajdhani.html")
    assert response.status_code == 200
    assert "12951" in response.text
    # train names are shown in title case ("Rajdhani Express"); station names stay in caps
    assert "<title>12951 Rajdhani Express Timetable: Mumbai to New Delhi Route</title>" in response.text
    assert "12951 Rajdhani Express: Mumbai Central to New Delhi Route &amp; Timetable" in response.text
    assert "Station Itinerary & Halt Timetable" in response.text
    assert "VADODARA JN" in response.text
    assert "KOTA JN" in response.text


def test_railway_timetable_train_number_shortcut(client):
    """Test accessing train by number directly."""
    response = client.get("/railway-timetable/12951.html", follow_redirects=False)
    # Either 301 redirect to canonical slug or 200
    if response.status_code == 301:
        assert "mumbai-central-to-new-delhi-route-of-mumbai-rajdhani-12951.html" in response.headers["location"]
    else:
        assert response.status_code == 200
        assert "12951" in response.text


def test_railway_timetable_city_trains(client):
    """Test trains arriving at destination city/station."""
    response = client.get("/railway-timetable/trains-to-mumbai-central.html")
    assert response.status_code == 200
    assert "MUMBAI CENTRAL" in response.text or "Mumbai Central" in response.text


def test_api_station_autocomplete(client):
    """Test station autocomplete endpoint."""
    response = client.get("/api/railway-timetable/stations?term=delhi&limit=5")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    assert any("DELHI" in item["name"].upper() for item in data)


def test_api_train_autocomplete(client):
    """Test train number/name autocomplete endpoint."""
    response = client.get("/api/railway-timetable/trains?term=12951&limit=5")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    assert data[0]["trainno"] == "12951"


def test_api_check_train_slug(client):
    """Test train check endpoint for SEO slug resolution."""
    response = client.get("/api/railway-timetable/check?train=12951")
    assert response.status_code == 200
    data = response.json()
    assert "slug" in data
    assert "mumbai-rajdhani" in data["slug"]


def test_railway_sitemap(client):
    """Test the XML sitemap generation."""
    response = client.get("/railway-timetable/sitemap.xml")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/xml"
    assert "<urlset" in response.text
    assert "/railway-timetable/" in response.text


def test_nonexistent_train_schedule(client):
    """Test 404 on nonexistent route."""
    response = client.get("/railway-timetable/trains-from-atlantis-to-narnia.html")
    assert response.status_code == 404


def test_vande_bharat_timetable(client):
    """Test Vande Bharat category in premier express timetable and lookup."""
    response = client.get("/railway-timetable/")
    assert response.status_code == 200
    assert "Vande Bharat" in response.text
    assert "22436" in response.text or "22439" in response.text
    assert "pane-vande_bharat" in response.text

    # Test direct lookup of Vande Bharat 22436 (New Delhi - Varanasi)
    response_train = client.get("/railway-timetable/22436.html")
    assert response_train.status_code == 200
    assert "22436 Vande Bharat Express" in response_train.text
    assert "NEW DELHI" in response_train.text
    assert "VARANASI" in response_train.text


def test_api_live_train_fares(client):
    """Test the live fares API hydration endpoint."""
    response = client.get("/api/railway-timetable/live-fares?origin=NDLS&destination=MMCT")
    assert response.status_code == 200
    data = response.json()
    assert "total_trains" in data
    assert "trains" in data
    assert data["total_trains"] > 0
    assert data["origin"] == "NDLS"
    assert data["destination"] == "MMCT"


