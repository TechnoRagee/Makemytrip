"""
Every train has its own page address, and no address shows a different train's timetable.

71 stored slugs belong to two or three trains each; opening train 13168 used to show train 12320, and
an unknown address showed any train of the same route. Uses the mirrored real timetable.
"""
import html
import re
from collections import defaultdict

import pytest

import flight_aggregator.cache as cache_mod
from flight_aggregator.cache.memory_cache import MemoryCache
from flight_aggregator.core.config import settings
from flight_aggregator.core.db_helper import get_db_connection
from flight_aggregator.services.railway_timetable_service import RailwayTimetableService as R, train_slug

PAGE = "/railway-timetable/{}.html"


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(cache_mod, "_cache_instance", MemoryCache())
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


@pytest.fixture(scope="module")
def trains():
    with get_db_connection() as conn:
        return conn.execute("SELECT trainno, slug, origin_slug, dest_slug FROM rail_time ORDER BY id").fetchall()


@pytest.fixture(scope="module")
def by_slug(trains):
    found = defaultdict(list)
    for t in trains:
        if t["trainno"] not in found[t["slug"]]:
            found[t["slug"]].append(t["trainno"])
    return found


def _shown_train(page: str) -> str:
    """The number in the page's heading."""
    return re.search(r"<h1[^>]*>\s*([0-9]+)", page).group(1)


def test_every_train_has_one_unique_address_containing_its_number(trains, by_slug):
    address = {}
    for t in trains:
        found = R.find_train_by_address(t["trainno"])
        assert found["trainno"] == t["trainno"]
        if len(by_slug.get(t["slug"], [])) > 1:
            assert found["slug"].endswith("-" + t["trainno"])
        else:
            assert not found["slug"].endswith("-" + t["trainno"])
        address[t["trainno"]] = found["slug"]
    assert len(set(address.values())) == len(address) == len({t["trainno"] for t in trains}) > 2000


def test_every_old_address_means_its_own_train_or_offers_a_choice(by_slug):
    shared = 0
    for slug, numbers in by_slug.items():
        found = R.find_train_by_address(slug)
        if len(numbers) == 1:
            assert found["trainno"] == numbers[0], slug
        else:
            shared += 1
            assert "trainno" not in found and found["known"] is True
            assert [c["trainno"] for c in found["choices"]] == numbers
    assert shared > 50


async def test_the_reported_case(client):
    """13168 and 12320 share one old address."""
    for number in ("13168", "12320"):
        res = await client.get(PAGE.format(number))
        assert res.status_code == 301
        own = res.headers["location"]
        assert own == PAGE.format(f"agra-cantt-to-kolkata-route-of-agc-koaa-exp-{number}")
        page = await client.get(own)
        assert page.status_code == 200 and _shown_train(page.text) == number
        assert f'<link rel="canonical" href="https://www.mapsofindia.com{own}">' in page.text

    old = await client.get(PAGE.format("agra-cantt-to-kolkata-route-of-agc-koaa-exp"))
    assert old.status_code == 200 and "Choose Your Train" in old.text and 'content="noindex' in old.text
    links = re.findall(r'<a href="([^"]+)" class="train-choice"', old.text)
    assert links == [PAGE.format(f"agra-cantt-to-kolkata-route-of-agc-koaa-exp-{n}") for n in ("12320", "13168")]


async def test_all_shared_addresses_lead_to_the_right_pages(client, by_slug):
    for slug, numbers in by_slug.items():
        if len(numbers) < 2:
            continue
        page = await client.get(PAGE.format(slug))
        links = re.findall(r'<a href="([^"]+)" class="train-choice"', page.text)
        assert len(links) == len(numbers)
        for link, number in zip(links, numbers):
            target = await client.get(link)
            assert target.status_code == 200 and _shown_train(target.text) == number, link


async def test_old_unique_addresses_resolve_directly_and_case_redirects(client, by_slug):
    unique = [(s, n[0]) for s, n in by_slug.items() if len(n) == 1]
    for slug, number in unique[::40]:
        res = await client.get(PAGE.format(slug))
        assert res.status_code == 200
        assert _shown_train(res.text) == number
        with_num = await client.get(PAGE.format(f"{slug}-{number}"))
        assert with_num.status_code == 301 and with_num.headers["location"] == PAGE.format(slug)
    upper = await client.get(PAGE.format(unique[0][0].upper()))
    assert upper.status_code == 301


async def test_unknown_train_on_a_known_route_is_not_replaced_by_another(client):
    res = await client.get(PAGE.format("mumbai-central-to-new-delhi-route-of-no-such-train"))
    assert res.status_code == 404
    assert "Not Found" in res.text and 'class="train-choice"' in res.text
    assert "TrainTrip" not in res.text  # no timetable of some train


@pytest.mark.parametrize("address", ["no-such-train", "99999", "a-to-b-route-of-c", "a-to-b-route-of-c-99999", "0", "9" * 400, "12951abc", "%25", "'"])
async def test_unknown_addresses_are_404(client, address):
    res = await client.get(PAGE.format(address))
    assert res.status_code == 404 and 'class="train-choice"' not in res.text


@pytest.mark.parametrize("address", ["12951", "012951", "12951-mumbai-rajdhani", "some-old-name-12951"])
async def test_number_is_what_counts(client, address):
    res = await client.get(PAGE.format(address))
    assert res.status_code == 301
    assert res.headers["location"] == PAGE.format("mumbai-central-to-new-delhi-route-of-mumbai-rajdhani")


def test_train_without_a_stored_slug_or_number():
    assert train_slug(None, "12951") == "12951" and train_slug("", 12951) == "12951"
    assert train_slug("a-to-b-route-of-special", "SPL") == "a-to-b-route-of-special"


async def test_lists_search_and_sitemap_link_straight_to_the_right_train(client, trains):
    numbers = {t["trainno"] for t in trains}
    index = (await client.get("/railway-timetable/")).text
    for group in R.get_premier_trains_by_category().values():
        assert all(f'/railway-timetable/{t["slug"]}.html' in index for t in group)
    pages = ["/railway-timetable/trains-to-kolkata.html", "/railway-timetable/trains-from-agra-cantt-to-kolkata.html"]
    for path in pages:
        text = html.unescape((await client.get(path)).text)
        links = set(re.findall(r"/railway-timetable/([a-z0-9-]+-route-of-[a-z0-9-]+)\.html", text))
        assert links and all((R.find_train_by_address(link) or {}).get("trainno") in numbers for link in links), path
    found = (await client.get("/api/railway-timetable/trains?term=13168")).json()[0]
    assert found["url"] == PAGE.format(found["slug"]) and found["slug"].endswith("-13168")
    check = (await client.get("/api/railway-timetable/check?train=13168 - AGC KOAA EXP")).json()
    assert check["url"] == found["url"]

    sitemap = (await client.get("/railway-timetable/sitemap.xml")).text
    listed = re.findall(r"/railway-timetable/([^<]+-route-of-[^<]+)\.html", sitemap)
    assert len(listed) == len(set(listed)) == len(numbers)


async def test_fixed_links_on_the_index_page_never_open_a_guessed_train(client, by_slug):
    """The template lists some trains by their old address."""
    index = (await client.get("/railway-timetable/")).text
    for address in set(re.findall(r'href="/railway-timetable/([a-z0-9-]+-route-of-[a-z0-9-]*[a-z])\.html"', index)):
        res = await client.get(PAGE.format(address))
        numbers = by_slug.get(address, [])
        if len(numbers) == 1:
            assert res.status_code == 200 and _shown_train(res.text) == numbers[0]
        else:
            assert res.status_code == (200 if numbers else 404) and "TrainTrip" not in res.text
