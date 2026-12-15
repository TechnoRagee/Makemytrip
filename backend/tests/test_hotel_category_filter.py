"""Hotel city API: the ?category= filter (it answered HTTP 500 for every value) against real data."""

import pytest
import pytest_asyncio

import flight_aggregator.cache as cache_mod
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.core.config import settings

CITY = "/api/v1/hotels/rajasthan/jaipur"


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    monkeypatch.setattr(cache_mod, "_cache_instance", MemoryCache())
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)  # this file sends more than 60 requests a minute


@pytest_asyncio.fixture
async def unfiltered(client):
    response = await client.get(CITY)
    assert response.status_code == 200
    return response.json()


async def _filtered(client, category):
    response = await client.get(CITY, params={"category": category})
    assert response.status_code == 200, (category, response.text[:200])
    return response.json()


def _expected(unfiltered, category):
    """Same rule as the SQL: either text contains the other, ignoring case."""
    wanted = category.strip().lower()
    return [h for h in unfiltered["hotels"] if wanted in h["category"].lower() or h["category"].lower() in wanted]


async def test_every_category_listed_for_the_city_can_be_filtered(client, unfiltered):
    assert len(unfiltered["categories"]) > 3
    for row in unfiltered["categories"]:
        data = await _filtered(client, row["category"])
        assert data["hotels"] == _expected(unfiltered, row["category"])
        assert data["total_hotels"] == len(data["hotels"]) >= row["cnt"]


@pytest.mark.parametrize("category", ["Hostel & Dormitory", "bed & BREAKFAST", "resort", "  Villa ", "5 Star Hotel", "Hot"])
async def test_special_characters_case_spaces_and_partial_names(client, unfiltered, category):
    data = await _filtered(client, category)
    assert data["hotels"] == _expected(unfiltered, category)
    assert data["hotels"], "expected at least one match"


@pytest.mark.parametrize("category", [
    "%", "_", "%%", "%s", "%(x)s", "100%", "!", "?", "\\", "'", '"', "`", ";", "होटल", "Zzz",
    "' OR '1'='1", "' OR 1=1 -- ", "x') OR ('1'='1", "'; DROP TABLE airports; -- ", "x' UNION SELECT 1 -- ",
])
async def test_wildcards_and_injection_text_are_plain_text(client, unfiltered, category):
    data = await _filtered(client, category)
    assert data["hotels"] == [] and data["total_hotels"] == 0
    assert data["category_filter"] == category


@pytest.mark.parametrize("category", ["all", "ALL", "", "   "])
async def test_no_filter_values_return_everything(client, unfiltered, category):
    assert (await _filtered(client, category))["hotels"] == unfiltered["hotels"]


async def test_injection_text_containing_a_category_name_only_filters(client, unfiltered):
    text = "'; DROP TABLE hotels; -- "  # contains "hotel", so it matches like any longer phrase would
    data = await _filtered(client, text)
    assert data["hotels"] == _expected(unfiltered, text)
    assert (await client.get(CITY)).json()["total_hotels"] == unfiltered["total_hotels"]


async def test_filter_changes_only_the_hotel_list(client, unfiltered):
    data = await _filtered(client, "Resort")
    assert list(data) == list(unfiltered)
    assert data["hotels"][0].keys() == unfiltered["hotels"][0].keys()
    depends_on_hotels = {"hotels", "total_hotels", "markers", "city_center", "category_filter"}
    for key in unfiltered.keys() - depends_on_hotels:
        assert data[key] == unfiltered[key], key


async def test_filter_works_for_another_state_and_a_cached_repeat(client):
    first = await client.get("/api/v1/hotels/kerala/munnar", params={"category": "Homestay"})
    second = await client.get("/api/v1/hotels/kerala/munnar", params={"category": "Homestay"})
    assert first.status_code == 200 and first.content == second.content
    assert all("homestay" in h["category"].lower() for h in first.json()["hotels"])
