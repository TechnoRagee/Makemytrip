"""
Data validation module: schema verification, missing field detection, quality scoring.
"""

import re
from typing import Dict, List, Optional, Tuple
from flight_aggregator.pipeline.normalizer import parse_datetime_strict
from flight_aggregator.schemas.raw import RawFlightItem

IATA_AIRPORT_REGEX = re.compile(r"^[A-Z]{3}$")
IATA_AIRLINE_REGEX = re.compile(r"^[A-Z0-9]{2,3}$")


class ValidationResult:
    def __init__(self, is_valid: bool, errors: List[str], quality_score: float):
        self.is_valid = is_valid
        self.errors = errors
        self.quality_score = quality_score  # 0.0 to 1.0


def validate_raw_flight(item: RawFlightItem) -> ValidationResult:
    """
    Validates a single raw flight record.
    Calculates a data quality score and identifies any schema anomalies.
    """
    errors: List[str] = []
    total_checks = 6
    passed_checks = 0

    # 1. Flight number validation
    if item.source_flight_no and len(item.source_flight_no.strip()) >= 3:
        passed_checks += 1
    else:
        errors.append("Missing or invalid flight number")

    # 2. Origin airport validation
    origin = (item.source_origin or "").strip().upper()
    if origin and IATA_AIRPORT_REGEX.match(origin):
        passed_checks += 1
    else:
        errors.append(f"Invalid origin airport IATA code: '{origin}'")

    # 3. Destination airport validation
    dest = (item.source_dest or "").strip().upper()
    if dest and IATA_AIRPORT_REGEX.match(dest):
        passed_checks += 1
    else:
        errors.append(f"Invalid destination airport IATA code: '{dest}'")

    if origin and dest and origin == dest:
        errors.append("Origin and destination cannot be the same airport")

    # 4. Price validation
    if item.source_price is not None and item.source_price > 0:
        passed_checks += 1
    else:
        errors.append("Missing or non-positive flight fare")

    # 5. Timing validation: both timestamps must be present AND parseable; otherwise the
    #    normalizer would silently substitute "now" and store the flight on the wrong day.
    dep = parse_datetime_strict(item.source_dep_time)
    arr = parse_datetime_strict(item.source_arr_time)
    if dep is not None and arr is not None:
        passed_checks += 1
    elif not item.source_dep_time or not item.source_arr_time:
        errors.append("Missing departure or arrival timestamp")
    else:
        errors.append("Unparseable departure or arrival timestamp")

    # 6. Airline validation
    if item.source_airline and len(item.source_airline.strip()) >= 2:
        passed_checks += 1
    else:
        errors.append("Missing or invalid airline identification")

    quality_score = round(passed_checks / total_checks, 2)
    # A flight is usable only if routing, flight number, pricing AND timestamps are valid
    is_valid = len([
        e for e in errors if "airport" in e or "flight number" in e or "fare" in e or "timestamp" in e
    ]) == 0

    return ValidationResult(is_valid=is_valid, errors=errors, quality_score=quality_score)
