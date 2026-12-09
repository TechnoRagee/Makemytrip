"""
Unit tests for data validation module.
"""

from flight_aggregator.schemas.raw import RawFlightItem
from flight_aggregator.pipeline.validator import validate_raw_flight


def test_validate_valid_flight():
    item = RawFlightItem(
        source_airline="IndiGo",
        source_flight_no="6E-204",
        source_origin="DEL",
        source_dest="BOM",
        source_dep_time="2026-10-15 08:00:00",
        source_arr_time="2026-10-15 10:15:00",
        source_price=4500.0,
    )
    result = validate_raw_flight(item)
    assert result.is_valid is True
    assert result.quality_score >= 0.8
    assert len(result.errors) == 0


def test_validate_invalid_airport_codes():
    item = RawFlightItem(
        source_airline="Air India",
        source_flight_no="AI-805",
        source_origin="DELHI",  # Should be 3-letter IATA DEL
        source_dest="BOM",
        source_price=5200.0,
    )
    result = validate_raw_flight(item)
    assert result.is_valid is False
    assert any("airport" in e for e in result.errors)


def test_validate_same_origin_and_destination():
    item = RawFlightItem(
        source_airline="SpiceJet",
        source_flight_no="SG-123",
        source_origin="DEL",
        source_dest="DEL",
        source_price=3000.0,
    )
    result = validate_raw_flight(item)
    assert any("Origin and destination cannot be the same" in e for e in result.errors)


def test_validate_missing_fare():
    item = RawFlightItem(
        source_airline="Akasa Air",
        source_flight_no="QP-110",
        source_origin="BLR",
        source_dest="HYD",
        source_price=0.0,  # Invalid fare
    )
    result = validate_raw_flight(item)
    assert result.is_valid is False
    assert any("fare" in e for e in result.errors)
