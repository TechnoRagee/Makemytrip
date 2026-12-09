"""
Duplicate detection and resolution module.
"""

import hashlib
from typing import Dict, List, Set, Tuple
from flight_aggregator.schemas.raw import RawFlightItem


def compute_flight_fingerprint(
    airline: str,
    flight_number: str,
    origin: str,
    destination: str,
    dep_time_iso: str,
) -> str:
    """
    Computes a deterministic MD5 hash fingerprint for a specific flight leg.
    """
    token = f"{airline.strip().upper()}:{flight_number.strip().upper()}:{origin.strip().upper()}:{destination.strip().upper()}:{dep_time_iso}"
    return hashlib.md5(token.encode("utf-8")).hexdigest()


def deduplicate_raw_batch(items: List[RawFlightItem]) -> Tuple[List[RawFlightItem], int]:
    """
    Filters out intra-batch duplicate flight records, keeping the lowest price record.
    Returns (deduplicated_items, duplicate_count).
    """
    seen: Dict[str, RawFlightItem] = {}
    duplicates = 0

    for item in items:
        flight_no = (item.source_flight_no or "").strip().upper()
        dep = (item.source_dep_time or "").strip()
        origin = (item.source_origin or "").strip().upper()
        dest = (item.source_dest or "").strip().upper()

        key = f"{flight_no}:{origin}:{dest}:{dep}"

        if key in seen:
            duplicates += 1
            # If current item has lower price, replace it
            existing_price = seen[key].source_price or float("inf")
            current_price = item.source_price or float("inf")
            if current_price < existing_price:
                seen[key] = item
        else:
            seen[key] = item

    return list(seen.values()), duplicates
