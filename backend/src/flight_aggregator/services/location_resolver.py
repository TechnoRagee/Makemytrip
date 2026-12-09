"""
Smart Location Resolver.
Maps city names, airport IATA codes, and railway station codes across all travel modalities.
"""

from typing import Dict, NamedTuple, Optional


class ResolvedLocation(NamedTuple):
    city: str
    airport_code: str
    station_code: str


# Comprehensive hub mapping for major transport corridors
LOCATION_DIRECTORY: Dict[str, ResolvedLocation] = {
    # Delhi NCR
    "DELHI": ResolvedLocation(city="Delhi", airport_code="DEL", station_code="NDLS"),
    "NEW DELHI": ResolvedLocation(city="Delhi", airport_code="DEL", station_code="NDLS"),
    "DEL": ResolvedLocation(city="Delhi", airport_code="DEL", station_code="NDLS"),
    "NDLS": ResolvedLocation(city="Delhi", airport_code="DEL", station_code="NDLS"),
    "NZM": ResolvedLocation(city="Delhi", airport_code="DEL", station_code="NZM"),

    # Mumbai
    "MUMBAI": ResolvedLocation(city="Mumbai", airport_code="BOM", station_code="MMCT"),
    "BOMBAY": ResolvedLocation(city="Mumbai", airport_code="BOM", station_code="MMCT"),
    "BOM": ResolvedLocation(city="Mumbai", airport_code="BOM", station_code="MMCT"),
    "MMCT": ResolvedLocation(city="Mumbai", airport_code="BOM", station_code="MMCT"),
    "BDTS": ResolvedLocation(city="Mumbai", airport_code="BOM", station_code="BDTS"),
    "CSMT": ResolvedLocation(city="Mumbai", airport_code="BOM", station_code="CSMT"),

    # Bengaluru
    "BENGALURU": ResolvedLocation(city="Bengaluru", airport_code="BLR", station_code="SBC"),
    "BANGALORE": ResolvedLocation(city="Bengaluru", airport_code="BLR", station_code="SBC"),
    "BLR": ResolvedLocation(city="Bengaluru", airport_code="BLR", station_code="SBC"),
    "SBC": ResolvedLocation(city="Bengaluru", airport_code="BLR", station_code="SBC"),

    # Chennai
    "CHENNAI": ResolvedLocation(city="Chennai", airport_code="MAA", station_code="MAS"),
    "MADRAS": ResolvedLocation(city="Chennai", airport_code="MAA", station_code="MAS"),
    "MAA": ResolvedLocation(city="Chennai", airport_code="MAA", station_code="MAS"),
    "MAS": ResolvedLocation(city="Chennai", airport_code="MAA", station_code="MAS"),

    # Hyderabad
    "HYDERABAD": ResolvedLocation(city="Hyderabad", airport_code="HYD", station_code="HYB"),
    "HYD": ResolvedLocation(city="Hyderabad", airport_code="HYD", station_code="HYB"),
    "HYB": ResolvedLocation(city="Hyderabad", airport_code="HYD", station_code="HYB"),
    "SC": ResolvedLocation(city="Hyderabad", airport_code="HYD", station_code="SC"),

    # Kolkata
    "KOLKATA": ResolvedLocation(city="Kolkata", airport_code="CCU", station_code="HWH"),
    "CALCUTTA": ResolvedLocation(city="Kolkata", airport_code="CCU", station_code="HWH"),
    "CCU": ResolvedLocation(city="Kolkata", airport_code="CCU", station_code="HWH"),
    "HWH": ResolvedLocation(city="Kolkata", airport_code="CCU", station_code="HWH"),
    "SDAH": ResolvedLocation(city="Kolkata", airport_code="CCU", station_code="SDAH"),

    # Jaipur
    "JAIPUR": ResolvedLocation(city="Jaipur", airport_code="JAI", station_code="JP"),
    "JAI": ResolvedLocation(city="Jaipur", airport_code="JAI", station_code="JP"),
    "JP": ResolvedLocation(city="Jaipur", airport_code="JAI", station_code="JP"),

    # Chandigarh
    "CHANDIGARH": ResolvedLocation(city="Chandigarh", airport_code="IXC", station_code="CDG"),
    "IXC": ResolvedLocation(city="Chandigarh", airport_code="IXC", station_code="CDG"),
    "CDG": ResolvedLocation(city="Chandigarh", airport_code="IXC", station_code="CDG"),

    # Goa
    "GOA": ResolvedLocation(city="Goa", airport_code="GOI", station_code="MAO"),
    "GOI": ResolvedLocation(city="Goa", airport_code="GOI", station_code="MAO"),
    "MAO": ResolvedLocation(city="Goa", airport_code="GOI", station_code="MAO"),

    # Pune
    "PUNE": ResolvedLocation(city="Pune", airport_code="PNQ", station_code="PUNE"),
    "PNQ": ResolvedLocation(city="Pune", airport_code="PNQ", station_code="PUNE"),

    # Ahmedabad
    "AHMEDABAD": ResolvedLocation(city="Ahmedabad", airport_code="AMD", station_code="ADI"),
    "AMD": ResolvedLocation(city="Ahmedabad", airport_code="AMD", station_code="ADI"),
    "ADI": ResolvedLocation(city="Ahmedabad", airport_code="AMD", station_code="ADI"),
}


class SmartLocationResolver:
    @classmethod
    def resolve(cls, input_text: str) -> ResolvedLocation:
        """
        Resolves an input string (e.g. 'Delhi', 'DEL', 'NDLS')
        into its corresponding city, airport IATA code, and railway station code.
        """
        cleaned = input_text.strip().upper()
        if cleaned in LOCATION_DIRECTORY:
            return LOCATION_DIRECTORY[cleaned]

        # Fallback heuristic: use input as city, code
        city_title = input_text.strip().title()
        code_upper = cleaned[:4]
        return ResolvedLocation(
            city=city_title,
            airport_code=code_upper[:3],
            station_code=code_upper,
        )
