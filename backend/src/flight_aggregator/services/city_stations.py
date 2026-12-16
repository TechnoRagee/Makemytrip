"""
Cities with several railway stations. Searching for the city covers all of them; a station name or code
("New Delhi", "Delhi Junction", "DLI") still means exactly that station.

Station codes as stored in rail_stations. Neighbouring cities that travellers search for by their own
name are not included (Ghaziabad, Faridabad, Gurgaon, Thane, Kalyan, Panvel, Aluva).
"""

import re
from typing import Dict, List, Optional, Tuple

CITY_STATIONS: Dict[str, Tuple[str, ...]] = {
    "delhi": ("NDLS", "NZM", "DLI", "ANVT", "DEC", "DEE", "SZM", "SSB", "DSA", "DKZ", "NNO", "NUR", "TKD", "PM", "DSJ", "OKA", "ANDI", "ANVR", "BHD", "BWSN", "MGLP"),
    "bengaluru": ("SBC", "YPR", "KJM", "BNC", "KGI", "BAND", "WFD", "BNCE", "CRLM"),
    "mumbai": ("CSMT", "MMCT", "LTT", "BDTS", "DR", "DDR", "BVI", "ADH", "KRLS"),
    "kolkata": ("HWH", "SDAH", "KOAA", "SRC", "SHM", "BNXR"),
    "chennai": ("MAS", "MS", "TBM", "PER", "MBM"),
    "hyderabad": ("HYB", "SC", "KCG", "LPI", "MJF"),
    "ahmedabad": ("ADI", "SBIB", "SBT", "SBI", "MAN", "CLDY"),
    "pune": ("PUNE", "SVJR", "KK", "GPR"),
    "lucknow": ("LKO", "LJN", "BNZ", "AMG", "LC"),
    "kanpur": ("CNB", "CPA", "PNK", "GOY"),
    "patna": ("PNBE", "RJPB", "PPTA", "PNC", "DNR", "GZH", "PWS"),
    "agra": ("AGC", "AF", "RKM", "IDH", "AGA", "JAB"),
    "varanasi": ("BSB", "MUV", "BCY", "KEI", "SRNT"),
    "allahabad": ("ALD", "ACOI", "COI", "PRG", "ALY", "PFM", "NYN", "SFG"),
    "jaipur": ("JP", "GADJ", "DPA", "GTJT", "KKU", "SNGN"),
    "nagpur": ("NGP", "AJNI", "ITR"),
    "trivandrum": ("TVC", "KCVL", "TVP"),
    "ernakulam": ("ERS", "ERN"),
    "bhopal": ("BPL", "HBJ"),
    "surat": ("ST", "UDN"),
    "jalandhar": ("JUC", "JRC"),
    "jodhpur": ("JU", "BGKT", "RKB"),
    "udaipur": ("UDZ", "RPZ"),
    "coimbatore": ("CBE", "CBF", "PTJ"),
    "guwahati": ("GHY", "KYQ", "NNGE"),
    "ranchi": ("RNC", "HTE"),
    "jabalpur": ("JBP", "MML"),
    "bareilly": ("BE", "BC", "IZN"),
    "goa": ("MAO", "VSG", "KRMI", "THVM", "QLM", "PERN"),
}

CITY_ALIASES = {
    "bangalore": "bengaluru",
    "bombay": "mumbai",
    "calcutta": "kolkata",
    "madras": "chennai",
    "prayagraj": "allahabad",
    "banaras": "varanasi",
    "thiruvananthapuram": "trivandrum",
    "kochi": "ernakulam",
    "cochin": "ernakulam",
}

# Everyday names of a station whose stored name is just the city's name
_STATION_ALIASES = {"old-delhi": "delhi", "purani-delhi": "delhi"}


def city_key(slug: str) -> Optional[str]:
    """'delhi' -> 'delhi', 'bangalore' -> 'bengaluru', 'new-delhi' -> None."""
    key = CITY_ALIASES.get(slug, slug)
    return key if key in CITY_STATIONS else None


def station_named_like_a_city(slug: str) -> Optional[str]:
    """
    'delhi-junction', 'delhi-jn', 'delhi-station' or 'old-delhi' -> 'delhi': the one station that is stored
    under the bare city name, when the visitor makes clear that the station is meant.
    """
    if slug in _STATION_ALIASES:
        return _STATION_ALIASES[slug]
    match = re.fullmatch(r"(.+)-(?:junction|jn|station)", slug)
    return match.group(1) if match and match.group(1) in CITY_STATIONS else None


def cities_starting_with(slug: str) -> List[str]:
    if len(slug) < 2:
        return []
    return list(dict.fromkeys(
        CITY_ALIASES.get(name, name) for name in (*CITY_STATIONS, *CITY_ALIASES) if name.startswith(slug)
    ))
