"""
Unit tests for data source adapters.
"""

from datetime import date
import pytest
from flight_aggregator.schemas.search import FlightSearchRequest
from flight_aggregator.sources.mock_source import MockFlightSource
from flight_aggregator.sources import get_source


@pytest.mark.asyncio
async def test_mock_source_collection():
    source = MockFlightSource()
    req = FlightSearchRequest(
        origin="DEL",
        destination="BOM",
        departure_date=date(2026, 10, 20),
    )
    batch = await source.collect(req)

    assert batch.source_name == "MOCK_FIXTURE_SOURCE"
    assert len(batch.raw_records) > 0
    assert batch.checksum is not None

    first = batch.raw_records[0]
    assert first.source_origin == "DEL"
    assert first.source_dest == "BOM"
    assert first.source_price > 0
    assert first.source_flight_no is not None


def test_source_factory():
    mock = get_source("mock")
    assert mock.name == "MOCK_FIXTURE_SOURCE"
    assert mock.source_type == "MOCK"

    playwright = get_source("playwright")
    assert playwright.name == "MMT_PLAYWRIGHT_AUTHORIZED"
