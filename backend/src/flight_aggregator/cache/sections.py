"""Which cache keys belong to which part of the site. Rate-limit keys (rl:*) are never listed."""

from typing import Dict, Tuple

CACHE_SECTIONS: Dict[str, Tuple[str, ...]] = {
    "hotels": ("hotels:*",),
    "flights": ("flight_search:*",),
    "trains": ("train_search:*",),
    "buses": ("bus_search:*",),
}
