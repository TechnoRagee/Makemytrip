"""
Flight Sources factory and registry.
"""

from typing import Dict
from flight_aggregator.sources.base import BaseFlightSource
from flight_aggregator.sources.mock_source import MockFlightSource
from flight_aggregator.sources.playwright_source import PlaywrightFlightSource
from flight_aggregator.sources.ndc_source import AirIndiaNDCSource

_SOURCE_REGISTRY: Dict[str, BaseFlightSource] = {
    "mock": MockFlightSource(),
    "playwright": PlaywrightFlightSource(),
    "ndc": AirIndiaNDCSource(),
}


def get_source(name: str = "mock") -> BaseFlightSource:
    """Retrieve source adapter by name or fallback to mock."""
    return _SOURCE_REGISTRY.get(name.lower(), _SOURCE_REGISTRY["mock"])


__all__ = [
    "BaseFlightSource",
    "MockFlightSource",
    "PlaywrightFlightSource",
    "AirIndiaNDCSource",
    "get_source",
]
