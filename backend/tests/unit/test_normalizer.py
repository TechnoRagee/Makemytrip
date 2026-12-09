"""
Unit tests for data normalization pipeline.
"""

from datetime import datetime, timezone
from flight_aggregator.pipeline.normalizer import (
    normalize_flight_number,
    normalize_duration,
    normalize_datetime_to_utc,
    normalize_currency_to_target,
)


def test_normalize_flight_number():
    assert normalize_flight_number("6E 204") == "6E-204"
    assert normalize_flight_number("ai-805") == "AI-805"
    assert normalize_flight_number("6E204") == "6E-204"
    assert normalize_flight_number("UK 993") == "UK-993"
    assert normalize_flight_number("") == "UNKNOWN"
    assert normalize_flight_number(None) == "UNKNOWN"


def test_normalize_duration():
    assert normalize_duration("2h 15m") == 135
    assert normalize_duration("1 hr 30 mins") == 90
    assert normalize_duration("02:15") == 135
    assert normalize_duration("145") == 145
    assert normalize_duration(120) == 120
    assert normalize_duration(None) == 0


def test_normalize_currency_to_target():
    # INR to INR
    amt, curr = normalize_currency_to_target(5000.0, "INR", "INR")
    assert amt == 5000.0
    assert curr == "INR"

    # USD to INR (at rate 83.5)
    amt, curr = normalize_currency_to_target(100.0, "USD", "INR")
    assert amt == 8350.0
    assert curr == "INR"

    # INR to USD
    amt, curr = normalize_currency_to_target(8350.0, "INR", "USD")
    assert amt == 100.0
    assert curr == "USD"


def test_normalize_datetime_to_utc():
    # ISO string with UTC
    dt = normalize_datetime_to_utc("2026-10-15T12:00:00Z")
    assert dt.tzinfo == timezone.utc
    assert dt.hour == 12

    # String with space
    dt2 = normalize_datetime_to_utc("2026-10-15 10:30:00")
    assert dt2.tzinfo == timezone.utc
