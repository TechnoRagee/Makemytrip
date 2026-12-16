"""Which cache keys belong to which part of the site. Rate-limit keys (rl:*) are never listed."""

from typing import Dict, Tuple

CACHE_SECTIONS: Dict[str, Tuple[str, ...]] = {
    "hotels": ("hotels:*", "admin_count:hotels:*"),
    "flights": ("flight_search:*", "flight_schedule:*", "admin_count:flights:*"),
    "trains": ("train_search:*", "rail:*", "admin_count:trains:*"),
    "buses": ("bus_search:*", "city_bus:*", "admin_count:buses:*"),
}

# Admin table -> section to clear after an edit or import
TABLE_SECTIONS: Dict[str, str] = {
    "flights": "flights",
    "flight_schedules": "flights",
    "airports": "flights",
    "airlines": "flights",
    "routes": "flights",
    "rail_time": "trains",
    "rail_route": "trains",
    "rail_stations": "trains",
    "bus_info": "buses",
    "bus_route_info": "buses",
    "intracity_bus_routes": "buses",
    "bus_services": "buses",
    "bus_operators": "buses",
    "hotels": "hotels",
}

# How long public page data stays cached, in seconds
TTL_SCHEDULES = 30 * 60
TTL_AUTOCOMPLETE = 5 * 60
TTL_SITEMAP = 6 * 60 * 60
TTL_ADMIN_COUNT = 60  # row totals in the admin grid
